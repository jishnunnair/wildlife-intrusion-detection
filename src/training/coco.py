"""Inspect local COCO and camera-trap category annotations without converting them."""
import json
import math
from collections import Counter, defaultdict
from pathlib import PurePosixPath, PureWindowsPath


def _identifier(value):
    return type(value) is int or (isinstance(value, str) and bool(value.strip()))


def _ids(rows):
    return Counter(row["id"] for row in rows if isinstance(row, dict) and _identifier(row.get("id")))


def _text(value):
    if isinstance(value, str) and value.strip().lower() not in {"", "unknown", "n/a", "unspecified", "none"}:
        return value.strip()
    return None


def _licenses(rows):
    found = {}
    if isinstance(rows, list):
        counts = _ids(rows)
        for row in rows:
            if isinstance(row, dict) and _identifier(row.get("id")) and counts[row["id"]] == 1:
                name, url = _text(row.get("name")), _text(row.get("url"))
                found[row["id"]] = f"{name} ({url})" if name and url else name or url
    return found


def _categories(rows):
    names = {}
    for row in rows:
        if not isinstance(row, dict) or not _identifier(row.get("id")) or row["id"] in names:
            raise ValueError("category IDs must be unique integers or nonempty strings")
        name = row.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("missing category name")
        names[row["id"]] = name.strip()
    if len(names) != len(set(names.values())):
        raise ValueError("duplicate category names")
    return names


def _targets(source, filename, media):
    if not isinstance(filename, str) or not filename.strip() or PureWindowsPath(filename).anchor:
        return []
    relative = PurePosixPath(filename.replace("\\", "/"))
    if ".." in relative.parts:
        return []
    batch = PurePosixPath(*source.parts[:3])
    bases = {batch, source.parent}
    if source.parent.name.lower() == "annotations" and source.parent != batch:
        bases.add(source.parent.parent)
    paths = {str(base / prefix / relative) for base in bases for prefix in ("", "images")}
    return sorted(path for path in paths if path in media and media[path]["kind"] == "image")


def _pixel_box(box, width, height):
    if not isinstance(box, list) or len(box) != 4 or not all(
        type(v) is int or (type(v) is float and math.isfinite(v)) for v in box
    ):
        raise ValueError("expected four finite pixel coordinates")
    x, y, w, h = box
    if not (0 <= x <= width and 0 <= y <= height and 0 < w <= width and 0 < h <= height
            and x + w <= width and y + h <= height):
        raise ValueError("COCO box exceeds image bounds or has nonpositive size")
    return tuple(box)


def _image_record(source, image, decoded, rows, ann_ids, names, issues):
    if decoded["status"] != "decoded":
        return dict(status="image_unusable", annotation=source)
    if any(k in image and (type(image[k]) is not int or decoded.get(k) != image[k]) for k in ("width", "height")):
        issues.append(dict(path=source, code="coco_dimension_mismatch", image_id=image["id"]))
        return dict(status="invalid_annotation", annotation=source)
    counts, tags, seen = Counter(), set(), set()
    clean = True
    for number, row in rows:
        try:
            if not _identifier(row.get("id")) or ann_ids[row["id"]] != 1:
                raise ValueError("missing or duplicate annotation ID")
            if not _identifier(row.get("category_id")) or row["category_id"] not in names:
                raise ValueError("undeclared category ID")
            label = names[row["category_id"]]
            if any(row.get(flag, 0) not in (False, 0) for flag in ("ignore", "iscrowd")):
                raise ValueError("crowd/ignore annotation requires manual review")
            if row.get("bbox") is None:
                if row.get("segmentation") or row.get("keypoints"):
                    raise ValueError("uninterpreted segmentation/keypoints without a bbox")
                tags.add(label)
                continue
            if not all(type(image.get(k)) is int and image[k] > 0 for k in ("width", "height")):
                raise ValueError("a COCO box requires declared image width and height")
            box = _pixel_box(row["bbox"], image["width"], image["height"])
            if (label, box) in seen:
                raise ValueError("duplicate COCO box")
            seen.add((label, box))
            counts[label] += 1
        except ValueError as exc:
            clean = False
            issues.append(dict(path=source, code="invalid_coco_annotation", row=number, detail=str(exc)))
    if not clean:
        status = "invalid_annotation"
    elif counts and tags:
        status = "partial_box_annotations"
    elif counts:
        status = "usable_boxes"
    elif tags:
        status = "image_level_labels_only"
    else:
        status = "empty_label_unverified"
    return dict(status=status, annotation=source, box_labels=dict(counts), image_labels=sorted(tags))


def _inspect_document(source, doc, media, claims, class_maps, issues):
    path = str(source)
    try:
        names = _categories(doc["categories"])
    except ValueError as exc:
        names = {}
        issues.append(dict(path=path, code="invalid_class_map", detail=str(exc)))
    class_maps.append(dict(path=path, format="COCO", names=list(names.values()),
                           categories=[{"id": k, "name": v} for k, v in names.items()]))

    image_ids = _ids(doc["images"])
    ann_ids = _ids(doc["annotations"])
    licenses = _licenses(doc.get("licenses"))
    info = doc.get("info") if isinstance(doc.get("info"), dict) else {}
    per_image = defaultdict(list)
    for i, row in enumerate(doc["annotations"], 1):
        if not isinstance(row, dict) or not _identifier(row.get("image_id")) or row["image_id"] not in image_ids:
            issues.append(dict(path=path, code="unknown_coco_image_id", row=i))
        else:
            per_image[row["image_id"]].append((i, row))
    for i, image in enumerate(doc["images"], 1):
        filename = image.get("file_name") if isinstance(image, dict) else None
        targets = _targets(source, filename, media)
        if len(targets) != 1:
            issues.append(dict(path=path, code="unresolved_coco_file_name", row=i, candidates=targets))
        for target in targets:
            if len(targets) != 1 or not _identifier(image.get("id")) or image_ids[image["id"]] != 1:
                issues.append(dict(path=path, code="ambiguous_coco_image", row=i, image=target))
                record = dict(status="ambiguous_pair", annotation=path)
            else:
                record = _image_record(path, image, media[target], per_image[image["id"]], ann_ids, names, issues)
                sequence = image.get("seq_id")
                if type(sequence) is int or _text(sequence):
                    batch = PurePosixPath(*source.parts[:3])
                    record["sequence_group"] = f"{batch} / COCO seq_id {json.dumps(sequence)}"
                license_id = image.get("license")
                license_text = licenses.get(license_id) if _identifier(license_id) else None
                for key, value in (("embedded_license", license_text), ("embedded_source", _text(info.get("url"))),
                                   ("embedded_contributor", _text(info.get("contributor")))):
                    if value:
                        record[key] = value
            claims[target].append(record)


def inspect_coco(root, candidates, media, class_maps, issues):
    """Collect COCO claims on exact relative paths within individual raw batches."""
    claims = defaultdict(list)
    recognized = set()
    for name in candidates:
        source = PurePosixPath(name)
        if source.suffix.lower() != ".json" or source.parts[:2] != ("data", "raw") or len(source.parts) < 4:
            continue
        try:
            if (root / name).stat().st_size > 64 * 1024 * 1024:
                issues.append(dict(path=name, code="json_over_64_mib"))
                continue
            with (root / name).open(encoding="utf-8-sig") as stream:
                doc = json.load(stream)
        except (OSError, ValueError, RecursionError) as exc:
            issues.append(dict(path=name, code="unreadable_json", detail=str(exc)))
            continue
        if isinstance(doc, dict) and all(isinstance(doc.get(k), list) for k in ("images", "categories", "annotations")):
            recognized.add(name)
            _inspect_document(source, doc, media, claims, class_maps, issues)
    return claims, recognized
