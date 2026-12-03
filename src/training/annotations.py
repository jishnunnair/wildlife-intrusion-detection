"""Inspect YOLO and COCO annotations using local, explicitly supplied class names."""
import math
import re
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

import yaml

from .coco import inspect_coco


class _ClassMapLoader(yaml.SafeLoader):
    """Reject duplicate keys instead of silently replacing a class definition."""

    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise ValueError("duplicate YAML mapping keys")
        return result


def _class_names(path):
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() in {".yaml", ".yml"}:
        definition = yaml.load(text, Loader=_ClassMapLoader)
        if not isinstance(definition, dict) or "names" not in definition:
            raise ValueError("missing YOLO names list or ID mapping")
        names = definition["names"]
        if isinstance(names, dict):
            indexed = {}
            for key, name in names.items():
                if type(key) not in (str, int) or not re.fullmatch(r"0|[1-9][0-9]*", str(key)):
                    raise ValueError("class IDs must be nonnegative integers")
                index = int(key)
                if index in indexed:
                    raise ValueError("duplicate class ID")
                indexed[index] = name
            if sorted(indexed) != list(range(len(indexed))):
                raise ValueError("YOLO class IDs must be consecutive from zero")
            names = [indexed[i] for i in range(len(indexed))]
        if "nc" in definition and (type(definition["nc"]) is not int
                                   or not isinstance(names, list) or definition["nc"] != len(names)):
            raise ValueError("nc does not match the names list")
    else:
        names = text.splitlines()
    if not isinstance(names, list) or not names or any(not isinstance(x, str) or not x.strip() for x in names):
        raise ValueError("expected nonempty ordered class names")
    names = [name.strip() for name in names]
    if len(names) != len(set(names)):
        raise ValueError("duplicate class names")
    return names


def _map_candidate(path):
    return path.name.lower() in {"classes.txt", "obj.names", "classes.names"} or (
        path.suffix.lower() in {".yaml", ".yml"} and path.stem.lower() in {"data", "dataset", "classes", "model"}
    )


def _name_source(label, maps_by_dir):
    # A map for the prepared data/ tree does not grant names to unrelated raw batches.
    parts = label.parts
    if parts[0] == "models":
        return None, []
    boundary = 1
    if parts[:2] == ("data", "raw"):
        boundary = min(3, len(parts) - 1)
    for directory in label.parents:
        if len(directory.parts) < boundary:
            break
        maps = maps_by_dir.get(directory)
        if maps:
            names = maps[0]["names"]
            if names and all(item["names"] == names for item in maps):
                return names, [item["path"] for item in maps]
            return None, [item["path"] for item in maps]
    return None, []


def _label_candidates(image):
    parts = list(image.parts)
    # Use the innermost images directory, preserving every nested path and split.
    for i in range(len(parts) - 2, -1, -1):
        if parts[i].lower() == "images":
            parts[i] = "labels"
            yield PurePosixPath(*parts).with_suffix(".txt")
            break
    yield image.with_suffix(".txt")


def _folder_hint(image):
    # Collect a directory name only. The reviewer must determine its meaning.
    parent = image.parent
    if image.parts[:2] != ("data", "raw") or len(parent.parts) < 4:
        return None
    if parent.name.lower() in {"images", "train", "val", "valid", "validation", "test", "training", "testing"}:
        return None
    return parent.name


def _box_row(line):
    fields = line.split()
    if len(fields) != 5:
        raise ValueError("expected class_id cx cy width height")
    if not re.fullmatch(r"[0-9]+", fields[0]):
        raise ValueError("class ID must be a nonnegative integer")
    class_id = int(fields[0])
    x, y, w, h = map(float, fields[1:])
    if not all(math.isfinite(v) for v in (x, y, w, h)):
        raise ValueError("non-finite box coordinates")
    if not (w > 0 and h > 0 and x - w / 2 >= 0 and x + w / 2 <= 1
            and y - h / 2 >= 0 and y + h / 2 <= 1):
        raise ValueError("box has zero/negative area or crosses an image edge")
    return class_id, x, y, w, h


def _inspect_label(root, label, names, issues):
    counts = Counter()
    seen = set()
    clean = True
    try:
        with (root / label).open(encoding="utf-8-sig") as stream:
            for line_no, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    box = _box_row(line)
                    if box in seen:
                        raise ValueError("duplicate box row")
                    seen.add(box)
                    if names and box[0] >= len(names):
                        raise ValueError("class ID absent from the class map")
                    counts[str(box[0])] += 1
                except ValueError as exc:
                    clean = False
                    issues.append(dict(path=label, code="invalid_box", line=line_no, detail=str(exc)))
    except (OSError, UnicodeError) as exc:
        clean = False
        issues.append(dict(path=label, code="unreadable_annotation", detail=str(exc)))
    return clean, counts


def inspect_annotations(root: Path, files: list[str], media: dict[str, dict]) -> dict:
    """Report declarations, per-image annotation evidence and counts on fully usable pairs.

    All input paths are inventory keys relative to root, using forward slashes.
    Labels are the publisher's strings. Directory hints never contribute to box counts.
    """
    issues = []
    maps = []
    maps_by_dir = defaultdict(list)
    text_paths = defaultdict(list)
    review_files = []
    for name in sorted(files):
        path = PurePosixPath(name)
        if _map_candidate(path):
            entry = dict(path=name, names=None)
            try:
                entry["names"] = _class_names(root / name)
            except (ValueError, OSError, yaml.YAMLError, RecursionError) as exc:
                issues.append(dict(path=name, code="invalid_class_map", detail=str(exc)))
            maps.append(entry)
            maps_by_dir[path.parent].append(entry)
        elif path.suffix.lower() == ".txt":
            text_paths[name.casefold()].append(name)
        elif (path.suffix.lower() in {".xml", ".json", ".jsonl"}
              and path.name.lower() not in {"intake.json", "provenance.json", "manifest.json",
                                            "model_manifest.json", "capture_groups.json"}):
            review_files.append(name)

    images = sorted(name for name, record in media.items() if record["kind"] == "image")
    matches = {}
    owners = defaultdict(list)
    for image in images:
        candidates = [label for path in _label_candidates(PurePosixPath(image))
                      for label in text_paths.get(str(path).casefold(), [])]
        matches[image] = candidates
        for label in candidates:
            owners[label].append(image)
    for paths in text_paths.values():
        for label in paths:
            if label not in owners and "labels" in {p.lower() for p in PurePosixPath(label).parent.parts}:
                issues.append(dict(path=label, code="orphan_label"))

    coco, recognized_json = inspect_coco(root, review_files, media, maps, issues)
    records = {}
    folder_hints = Counter()
    for image, candidates in matches.items():
        record = records[image] = {}
        if image in coco:
            claims = coco[image]
            if len(claims) == 1 and not candidates:
                records[image] = claims[0]
            else:
                sources = sorted(set(candidates + [claim["annotation"] for claim in claims]))
                record.update(status="conflicting_annotation_sources", candidates=sources)
                issues.append(dict(path=image, code="conflicting_annotation_sources", candidates=sources))
                for key in ("sequence_group", "embedded_license", "embedded_source", "embedded_contributor"):
                    values = {claim[key] for claim in claims if key in claim}
                    if len(values) == 1:
                        record[key] = values.pop()
                        record[key + "_sources"] = sorted({c["annotation"] for c in claims if key in c})
                    elif len(values) > 1:
                        issues.append(dict(path=image, code="conflicting_" + key, candidates=sorted(values)))
            continue
        if not candidates:
            record["status"] = "missing_yolo_label"
            hint = _folder_hint(PurePosixPath(image))
            if hint:
                folder_hints[hint] += 1
            continue
        if len(candidates) > 1 or len(owners[candidates[0]]) > 1:
            record.update(status="ambiguous_pair", candidates=candidates)
            issues.append(dict(path=image, code="ambiguous_pair", candidates=candidates))
            continue

        label = candidates[0]
        names, sources = _name_source(PurePosixPath(label), maps_by_dir)
        clean, counts = _inspect_label(root, label, names, issues)
        record.update(annotation=label, class_maps=sources, valid_rows_by_id=dict(counts))
        if not clean:
            record["status"] = "invalid_annotation"
        elif media[image]["status"] != "decoded":
            record["status"] = "image_unusable"
        elif not counts:
            record["status"] = "empty_label_unverified"
        elif not names:
            record["status"] = "unresolved_class_map"
            issues.append(dict(path=label, code="unresolved_class_map", candidates=sources))
        else:
            record["status"] = "usable_boxes"
            record["box_labels"] = {names[int(i)]: n for i, n in counts.items()}

    totals = Counter()
    by_split = defaultdict(Counter)
    image_labels = Counter()
    for image, record in records.items():
        if record["status"] in {"usable_boxes", "partial_box_annotations", "image_level_labels_only"}:
            image_labels.update(record.get("image_labels", []))
            if record.get("box_labels") and media[image].get("exif_orientation", 1) != 1:
                record["status"] = "orientation_requires_review"
                issues.append(dict(path=image, code="orientation_requires_review"))
                continue
            if record["status"] == "usable_boxes":
                totals.update(record["box_labels"])
                by_split[media[image].get("split", "unknown")].update(record["box_labels"])
    return {
        "class_maps": maps,
        "labels": dict(sorted(totals.items())),
        "image_level_labels": dict(sorted(image_labels.items())),
        "usable_boxes": totals.total(),
        "labels_by_split": {split: dict(counts) for split, counts in sorted(by_split.items())},
        "image_status_counts": dict(Counter(record["status"] for record in records.values())),
        "images": records,
        "folder_label_hints": dict(sorted(folder_hints.items())),
        "uninterpreted_json_xml": [path for path in review_files if path not in recognized_json],
        "issues": issues,
    }
