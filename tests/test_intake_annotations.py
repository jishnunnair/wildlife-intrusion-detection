"""Synthetic YOLO and COCO annotations, including a decoded camera-trap-style fixture."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src.training.annotations import inspect_annotations
from src.training.media_audit import inspect_media

import cv2
import numpy as np


class SyntheticAnnotationIntake(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.paths = []
        self.media = {}

    def source(self, path, content):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        self.paths.append(path)

    def image(self, path, split="train", status="decoded"):
        self.paths.append(path)
        self.media[path] = dict(kind="image", status=status, split=split, width=100, height=50)
        return path

    def audit(self):
        return inspect_annotations(self.root, self.paths, self.media)

    def test_nested_pairs_use_ordered_names_from_their_own_batch(self):
        first = "data/raw/first"
        self.source(first + "/data.yaml", "nc: 2\nnames: {1: synthetic_fox, 0: synthetic_deer}")
        self.image(first + "/images/train/site-a/a.jpg")
        self.source(first + "/labels/train/site-a/a.txt", "1 .5 .5 1 1\n0 .4 .4 .2 .2")
        second = "data/raw/second"
        self.source(second + "/classes.txt", "synthetic_bear\n")
        self.image(second + "/test/images/site-a/a.png", split="test")
        self.source(second + "/test/labels/site-a/a.txt", "0 .5 .5 .1 .1")
        self.source("data/dataset.yaml", "names: [synthetic_bird]")
        self.image("data/images/val/site-a/a.png", split="val")
        self.source("data/labels/val/site-a/a.txt", "0 .5 .5 .2 .2")

        report = self.audit()
        self.assertEqual(report["usable_boxes"], 4)
        self.assertEqual(report["labels_by_split"], {
            "train": {"synthetic_deer": 1, "synthetic_fox": 1},
            "test": {"synthetic_bear": 1}, "val": {"synthetic_bird": 1},
        })
        self.assertEqual(report["issues"], [])

    def test_unmapped_ids_and_classification_folder_names_remain_unresolved(self):
        self.source("models/classes.txt", "synthetic_model_only")
        self.source("data/dataset.yaml", "names: [synthetic_derived_only]")
        image = self.image("data/raw/other/images/train/a.png")
        self.source("data/raw/other/labels/train/a.txt", "0 .3 .3 .2 .2")
        self.image("data/raw/unbatched.png")
        self.source("data/raw/unbatched.txt", "0 .3 .3 .2 .2")
        unlabeled = self.image("data/raw/classification/train/synthetic_fox/a.jpg")
        self.source("data/raw/other/instances_train.json", '{"categories":[]}')
        self.source("data/raw/other/annotation.xml", "<annotation/>")
        self.source("data/raw/other/provenance.json", "{}")
        report = self.audit()

        self.assertEqual(report["usable_boxes"], 0)
        self.assertEqual(report["labels"], {})
        self.assertEqual(report["folder_label_hints"], {"synthetic_fox": 1})
        self.assertEqual(report["images"][image]["valid_rows_by_id"], {"0": 1})
        self.assertEqual(report["images"][image]["status"], "unresolved_class_map")
        self.assertEqual(report["images"][unlabeled]["status"], "missing_yolo_label")
        self.assertEqual(report["uninterpreted_json_xml"],
                         ["data/raw/other/annotation.xml", "data/raw/other/instances_train.json"])

    def test_bad_rows_are_located_and_exclude_the_entire_image(self):
        self.image("data/images/train/a.png")
        self.source("data/classes.txt", "synthetic_deer")
        good = "0 .5 .5 .2 .2"
        bad = ["0 NaN .4 .2 .2", "0 .5 .5 0 .2", "0 .5 .05 .2 .2", "1 .5 .5 .2 .2",
               "-1 .5 .5 .2 .2", "0 .5 .5 inf .2", "0 10 20 20", good]
        self.source("data/labels/train/a.txt", "\n".join([good, *bad]))
        report = self.audit()

        self.assertEqual(report["usable_boxes"], 0)
        self.assertEqual(report["image_status_counts"], {"invalid_annotation": 1})
        self.assertEqual(report["images"]["data/images/train/a.png"]["valid_rows_by_id"], {"0": 1})
        self.assertEqual([i["line"] for i in report["issues"]], list(range(2, 10)))

    def test_conflicting_maps_duplicates_and_gaps_are_not_silently_resolved(self):
        for batch, mapping in [("conflict", "names: [synthetic_b]"),
                               ("duplicate", "names: {0: a, 0: b}"), ("gap", "names: {1: c}")]:
            base = "data/raw/" + batch
            self.source(base + "/dataset.yaml", mapping)
            self.source(base + "/classes.txt", "synthetic_a")
            self.image(base + "/train/images/a.png")
            self.source(base + "/train/labels/a.txt", "0 .5 .5 .2 .2")
        report = self.audit()
        self.assertEqual(report["image_status_counts"], {"unresolved_class_map": 3})
        self.assertEqual(sum(i["code"] == "invalid_class_map" for i in report["issues"]), 2)
        self.assertEqual(report["usable_boxes"], 0)

    def test_empty_corrupt_orphan_and_ambiguous_annotations(self):
        base = "data/raw/mixed"
        self.source(base + "/classes.txt", "synthetic_deer")
        for stem, image_type in [("same", "png"), ("same", "jpeg"), ("sidecar", "png"),
                                 ("empty", "png"), ("damaged", "png"), ("bad_encoding", "png")]:
            self.image(f"{base}/images/test/{stem}.{image_type}", split="test",
                       status="corrupt" if stem == "damaged" else "decoded")
        for stem in ("same", "sidecar", "damaged", "orphan"):
            self.source(f"{base}/labels/test/{stem}.txt", "0 .5 .5 .25 .25")
        self.source(base + "/images/test/sidecar.txt", "0 .5 .5 .25 .25")
        self.source(base + "/labels/test/empty.txt", "\n")
        self.source(base + "/labels/test/bad_encoding.txt", b"\xff")
        report = self.audit()

        self.assertEqual(report["usable_boxes"], 0)
        self.assertEqual(report["image_status_counts"], {
            "ambiguous_pair": 3, "empty_label_unverified": 1, "image_unusable": 1,
            "invalid_annotation": 1,
        })
        self.assertIn({"path": base + "/labels/test/orphan.txt", "code": "orphan_label"}, report["issues"])

    def coco(self, source, images, rows, **metadata):
        categories = [{"id": 53, "name": "synthetic_fox"}, {"id": "cat-9", "name": "synthetic_bear"}]
        self.source(source, json.dumps(dict(images=images, annotations=rows, categories=categories, **metadata)))

    def test_coco_pixel_boxes_and_camera_trap_image_labels_are_separate(self):
        base = "data/raw/photos"
        images = []
        for i in range(2):
            name = f"train/site-{i}/frame.png"
            image = self.image(f"{base}/images/{name}")
            path = self.root / image
            path.parent.mkdir(parents=True)
            self.assertTrue(cv2.imwrite(str(path), np.full((50, 100, 3), i, dtype=np.uint8)))
            self.media[image].update(inspect_media(self.root, [image])[image])
            images.append({"id": str(i), "file_name": name, "width": 100, "height": 50,
                           "seq_id": "synthetic-sequence", "license": i})
        self.coco(f"{base}/annotations/instances.json", images, [
            {"id": "a", "image_id": "0", "category_id": "cat-9", "bbox": [0, 0, 100, 50]},
            {"id": "b", "image_id": "1", "category_id": 53},
        ], licenses=[dict(id=0, name="synthetic license")],
            info=dict(url="https://example.invalid/dataset", contributor="synthetic provider"))
        report = self.audit()
        self.assertEqual(report["labels"], {"synthetic_bear": 1})
        self.assertEqual(report["labels_by_split"], {"train": {"synthetic_bear": 1}})
        self.assertEqual(report["image_level_labels"], {"synthetic_fox": 1})
        self.assertEqual(report["image_status_counts"], {"image_level_labels_only": 1, "usable_boxes": 1})
        self.assertEqual(report["uninterpreted_json_xml"], [])
        self.assertEqual(report["issues"], [])
        first, second = report["images"].values()
        self.assertEqual(first["sequence_group"], second["sequence_group"])
        self.assertTrue(first["sequence_group"].startswith("data/raw/photos / COCO seq_id "))
        self.assertEqual(first["embedded_contributor"], "synthetic provider")
        self.assertEqual(first["embedded_source"], "https://example.invalid/dataset")
        self.assertEqual(first["embedded_license"], "synthetic license")
        self.assertNotIn("embedded_license", second)

    def test_coco_ignores_ambiguous_and_out_of_batch_paths(self):
        base = "data/raw/coco"
        self.image(f"{base}/images/a.png")
        self.image(f"{base}/a.png")
        self.image(f"{base}/images/train/nested.png")
        self.image(f"{base}/images/test/nested.png")
        self.image("data/raw/other/other.png")
        self.coco(f"{base}/instances.json",
                  [dict(id=i, file_name=name) for i, name in enumerate(
                      ("a.png", "nested.png", "../other/other.png", "C:/other.png"))], [])
        report = self.audit()
        self.assertEqual(report["usable_boxes"], 0)
        self.assertEqual(report["image_status_counts"], {"missing_yolo_label": 3, "ambiguous_pair": 2})
        self.assertEqual(sum(i["code"] == "unresolved_coco_file_name" for i in report["issues"]), 4)

    def test_coco_exclusions_and_conflicting_annotation_sources(self):
        base = "data/raw/coco/train"
        images, rows = [], []
        cases = ["crowd", "ignored", "out_of_bounds", "unknown_id", "nan", "duplicate_box",
                 "dimensions", "duplicate_id", "duplicate_id_again", "corrupt", "yolo", "second_coco",
                 "mixed", "rotated", "degenerate"]
        for i, case in enumerate(cases):
            path = self.image(f"{base}/{case}.png", status="corrupt" if case == "corrupt" else "decoded")
            if case == "rotated":
                self.media[path]["exif_orientation"] = 6
            images.append(dict(id=i, file_name=case + ".png", width=101 if case == "dimensions" else 100, height=50))
            row = dict(id="dupe" if case.startswith("duplicate_id") else i, image_id=i,
                       category_id=123 if case == "unknown_id" else 53, bbox=[2, 3, 5, 7])
            if case in ("crowd", "ignored"):
                row["iscrowd" if case == "crowd" else "ignore"] = 1
            if case in ("out_of_bounds", "nan", "degenerate"):
                row["bbox"] = [0, 0, {"out_of_bounds": 101, "nan": float("nan"), "degenerate": 0}[case], 10]
            rows.append(row)
            if case == "duplicate_box":
                rows.append(dict(row, id="repeat_box"))
            if case == "yolo":
                self.source(f"{base}/{case}.txt", "0 .2 .3 .1 .1")
            if case == "second_coco":
                self.coco(f"{base}/second.json", [images[-1]], [row])
            if case == "mixed":
                rows.append(dict(id="whole_frame", image_id=i, category_id="cat-9"))
        self.coco(f"{base}/instances.json", images, rows)
        report = self.audit()
        self.assertEqual(report["usable_boxes"], 0)
        self.assertEqual(report["image_level_labels"], {"synthetic_bear": 1})
        self.assertEqual(report["image_status_counts"], {
            "invalid_annotation": 10, "image_unusable": 1, "conflicting_annotation_sources": 2,
            "partial_box_annotations": 1, "orientation_requires_review": 1,
        })
