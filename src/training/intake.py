"""Inspect local wildlife inputs and write a private JSON report."""
import csv
import json
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path, PurePosixPath

from src.backend.store import digest
from .annotations import inspect_annotations
from .media_audit import IMAGE_EXTENSIONS, VIDEO_EXTENSIONS, find_overlap, inspect_media


ROOT = Path(__file__).resolve().parents[2]
INPUT_DIRS = ("data/raw", "data/images", "data/labels", "data/videos", "evaluation", "models")
MANIFEST = "data/intake.csv"
REPORT = "outputs/intake/report.json"
UNKNOWN = "unknown"
WEIGHTS = {".pt", ".pth", ".onnx", ".engine", ".safetensors", ".weights", ".tflite", ".ckpt"}
SPLITS = {"train": "train", "training": "train", "val": "val", "valid": "val",
          "validation": "val", "test": "test", "testing": "test", "evaluation": "test"}
METADATA = ("split", "capture_group", "source", "license", "clip_role")


def collect(root):
    files, folders, issues = [], {}, []

    def linked(path):
        if path.is_symlink() or path.is_junction():
            issues.append({"path": path.relative_to(root).as_posix(), "issue": "skipped_link"})
            return True
        return False

    def walk_error(error):
        relative = Path(error.filename).relative_to(root).as_posix()
        issues.append({"path": relative, "issue": "unreadable_directory"})

    data_link = linked(root / "data")
    for name in INPUT_DIRS:
        directory = root / name
        if (name.startswith("data/") and data_link) or linked(directory):
            folders[name] = "skipped_link"
            continue
        if not directory.is_dir():
            if directory.exists():
                folders[name] = "not_a_directory"
                issues.append({"path": name, "issue": "expected_directory"})
            else:
                folders[name] = "absent"
            continue
        folders[name] = "present"
        for parent, dirs, names in directory.walk(on_error=walk_error):
            dirs[:] = sorted(d for d in dirs if not linked(parent / d))
            for filename in names:
                path = parent / filename
                if not linked(path) and path.is_file():
                    relative = path.relative_to(root).as_posix()
                    if relative != "data/raw/README.md":
                        files.append(relative)
    if not data_link and (root / "data").is_dir():
        for path in (root / "data").iterdir():
            if path.is_file() and not linked(path):
                files.append(path.relative_to(root).as_posix())
    return sorted(files), folders, issues


def read_manifest(root, files, issues):
    records, seen = {}, set()
    if MANIFEST not in files:
        return records
    try:
        with (root / MANIFEST).open(encoding="utf-8-sig", newline="") as stream:
            rows = csv.DictReader(stream, strict=True)
            headers = rows.fieldnames or []
            if "path" not in headers or len(set(headers)) != len(headers):
                raise ValueError("Expected a unique 'path' column and unique column names.")
            for row in rows:
                path = (row["path"] or "").strip().replace("\\", "/")
                location = {"path": MANIFEST, "line": rows.line_num, "entry": path}
                if path not in files or path == MANIFEST:
                    issues.append({**location, "issue": "path_does_not_match_an_input"})
                    continue
                if path in seen:
                    records.pop(path, None)
                    issues.append({**location, "issue": "duplicate_manifest_entry"})
                    continue
                seen.add(path)
                if None in row:
                    issues.append({**location, "issue": "too_many_columns"})
                    continue
                fields = {key: (row.get(key) or "").strip() for key in METADATA}
                for key, value in fields.items():
                    if value.lower() in {"", "unknown", "n/a"}:
                        fields[key] = UNKNOWN
                for key, options in (("split", SPLITS), ("clip_role", {"positive": "positive",
                                                                       "negative": "negative"})):
                    value = fields[key].lower()
                    if value != UNKNOWN and value not in options:
                        issues.append({**location, "issue": f"invalid_{key}", "value": value})
                    fields[key] = options.get(value, UNKNOWN)
                records[path] = fields
    except (OSError, UnicodeError, csv.Error, ValueError) as exc:
        issues.append({"path": MANIFEST, "issue": "unreadable_manifest", "detail": str(exc)})
        return {}
    return records


def resolve_split(path, declared, issues):
    parts = PurePosixPath(path).parts
    if parts[:2] == ("data", "raw"):
        directories = parts[3:-1]  # batch name itself carries no split evidence
    else:
        directories = parts[1:-1]
    found = {SPLITS[p.lower()] for p in directories if p.lower() in SPLITS}
    if declared != UNKNOWN:
        found.add(declared)
    if len(found) > 1:
        issues.append({"path": path, "issue": "conflicting_splits", "values": sorted(found)})
        return UNKNOWN, "conflict"
    if found:
        return found.pop(), "manifest" if declared != UNKNOWN else "directory"
    if parts[:2] == ("data", "videos") or (parts[0] == "evaluation"
                                           and PurePosixPath(path).suffix.lower() in VIDEO_EXTENSIONS):
        return "test", "evaluation intake directory"
    return UNKNOWN, UNKNOWN


def file_kind(path):
    name = PurePosixPath(path)
    ext = name.suffix.lower()
    # Model illustrations and generated YOLO mosaics have no standing as dataset examples.
    if ((name.parts[0] == "models" or name.parts[:2] == ("evaluation", "runs"))
            and ext in IMAGE_EXTENSIONS | VIDEO_EXTENSIONS):
        return "model_run_artifact"
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in VIDEO_EXTENSIONS:
        return "video"
    if ext in WEIGHTS:
        return "weight_candidate"
    if ext in {".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar"}:
        return "unopened_archive"
    if name.name.lower().startswith(("license", "licence", "copying", "provenance", "attribution")):
        return "rights_or_source_document"
    return "other"


def test_clips(media, overlap):
    linked = {path for group in overlap["split_overlaps"] for path in group["paths"]}
    has_reference = any(item["split"] == "train" for item in media.values())
    unknown_groups = bool(overlap["unknown_capture_group"] or overlap["unknown_split"])
    result = {}
    for path, item in media.items():
        if item["kind"] != "video" or item["split"] != "test":
            continue
        if path in linked:
            relationship = "shared_across_splits"
        elif not has_reference or unknown_groups:
            relationship = "unknown"
        else:
            relationship = "no_known_cross_split_link"
        result[path] = {"decode": item["status"], "declared_role": item["declared_clip_role"],
                        "capture_group": item["capture_group"], "split_check": relationship}
    return result


def audit(root):
    files, folders, issues = collect(root)
    if issues:
        status = "inventory_incomplete"
    else:
        status = "manual_review_required" if files else "awaiting_inputs"
    manifest = read_manifest(root, set(files), issues)
    inventory = {}
    for path in files:
        kind = file_kind(path)
        fields = manifest.get(path, {})
        record = {"kind": kind, "source": fields.get("source", UNKNOWN),
                  "license": fields.get("license", UNKNOWN)}
        if kind in {"weight_candidate", "unopened_archive"}:
            try:
                record["size_bytes"] = (root / path).stat().st_size
                record["sha256"] = digest(root / path)
                if not record["size_bytes"]:
                    issues.append({"path": path, "issue": "empty_artifact"})
            except OSError as exc:
                issues.append({"path": path, "issue": "unreadable_artifact", "detail": str(exc)})
        inventory[path] = record

    paths = [p for p, item in inventory.items() if item["kind"] in {"image", "video"}]
    media = inspect_media(root, paths)
    for path, item in media.items():
        fields = manifest.get(path, {})
        item["split"], item["split_evidence"] = resolve_split(path, fields.get("split", UNKNOWN), issues)
        item["capture_group"] = fields.get("capture_group", UNKNOWN)
        if item["kind"] == "video":
            item["declared_clip_role"] = fields.get("clip_role", UNKNOWN)

    annotation_inputs = [path for path in files if not path.startswith("evaluation/runs/")]
    annotations = inspect_annotations(root, annotation_inputs, media)
    for path, annotated in annotations["images"].items():
        if "sequence_group" in annotated:
            media[path]["sequence_group"] = annotated["sequence_group"]
        for field in ("license", "source"):
            embedded = annotated.get("embedded_" + field)
            if embedded:
                declared = inventory[path][field]
                if declared == UNKNOWN:
                    inventory[path][field] = embedded
                elif declared != embedded:
                    issues.append({"path": path, "issue": f"review_{field}_declarations",
                                   "manifest": declared, "annotation": embedded})
    overlap = find_overlap(media)
    counts = Counter(item["kind"] for item in inventory.values())
    roles = Counter(item["declared_clip_role"] for item in media.values()
                    if item["kind"] == "video" and item["status"] == "decoded"
                    and item["split"] == "test")
    if annotations["usable_boxes"]:
        evidence = "mapped_boxes_found"
    elif annotations["image_level_labels"]:
        evidence = "image_level_labels_found"
    elif not paths:
        evidence = "no_dataset_media_inspected"
    else:
        evidence = "no_usable_boxes_found"
    return {
        "version": 1, "status": status,
        "folders": folders, "inventory": inventory, "media": media,
        "annotations": annotations, "relationships": overlap, "intake_issues": issues,
        "test_clip_candidates": test_clips(media, overlap),
        "summary": {
            "detection_evidence": evidence,
            "images": counts["image"], "videos": counts["video"],
            "weight_candidates": counts["weight_candidate"], "archives": counts["unopened_archive"],
            "media_status": dict(Counter(item["status"] for item in media.values())),
            "usable_boxes": annotations["usable_boxes"], "box_counts_by_label": annotations["labels"],
            "class_map_files": len(annotations["class_maps"]),
            "declared_test_clip_roles": dict(roles),
            "duplicate_families": len(overlap["duplicates"]),
            "cross_split_families": len(overlap["split_overlaps"]),
            "media_without_capture_group": len(overlap["unknown_capture_group"]),
            "media_without_split": sum(item["split"] == UNKNOWN for item in media.values()),
            "files_with_declared_source": sum(item["source"] != UNKNOWN for item in inventory.values()),
            "files_with_declared_license": sum(item["license"] != UNKNOWN for item in inventory.values()),
        },
    }


def write_report(root, report):
    target = root / REPORT
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as tmp:
        temporary = Path(tmp.name)
    try:
        with temporary.open("w", encoding="utf-8") as out:
            json.dump(report, out, ensure_ascii=False, indent=2, allow_nan=False)
            out.write("\n")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    report = audit(ROOT)
    write_report(ROOT, report)
    summary = report["summary"]
    print(f"Dataset intake: {report['status'].replace('_', ' ')}")
    print(f"Detection evidence: {summary['detection_evidence'].replace('_', ' ')}")
    print(f"Images: {summary['images']} | videos: {summary['videos']} | "
          f"weight candidates: {summary['weight_candidates']} | unopened archives: {summary['archives']}")
    print(f"Usable boxes: {summary['usable_boxes']} | boxes by supplied label: "
          f"{json.dumps(summary['box_counts_by_label'])}")
    print(f"Class maps: {summary['class_map_files']} | image annotation status: "
          f"{json.dumps(report['annotations']['image_status_counts'])}")
    if report["annotations"].get("image_level_labels"):
        print(f"Image-level labels: {json.dumps(report['annotations']['image_level_labels'])}")
    if report["annotations"]["folder_label_hints"]:
        print(f"Folder-name hints for review: {json.dumps(report['annotations']['folder_label_hints'])}")
    if report["annotations"]["uninterpreted_json_xml"]:
        print(f"Annotation candidates requiring format review: {len(report['annotations']['uninterpreted_json_xml'])}")
    print(f"Corrupt media: {summary['media_status'].get('corrupt', 0)} | "
          f"unchecked media: {summary['media_status'].get('unchecked', 0)} | "
          f"annotation issues: {len(report['annotations']['issues'])}")
    print(f"Duplicate families: {summary['duplicate_families']} | known cross-split families: "
          f"{summary['cross_split_families']} | near-match candidates: {len(report['relationships']['near_matches'])}")
    print(f"Missing capture groups: {summary['media_without_capture_group']} | "
          f"missing splits: {summary['media_without_split']}")
    print(f"Decoded test clips by supplied role: {json.dumps(summary['declared_test_clip_roles'])}")
    print(f"Declared source: {summary['files_with_declared_source']} files | "
          f"declared license: {summary['files_with_declared_license']} files | missing values: unknown")
    print(f"Intake issues: {len(report['intake_issues'])} | private report: {REPORT}")


if __name__ == "__main__":
    try:
        main()
    except OSError as error:
        sys.exit(f"Intake could not complete: {error}")
