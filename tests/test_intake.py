"""Synthetic intake fixtures. No wildlife media or trained weights are used."""
import csv
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from src.training.intake import MANIFEST, REPORT, audit, write_report


class SyntheticIntake(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def put(self, path, content):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)

    def manifest(self, rows):
        with (self.root / MANIFEST).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["path", "split", "capture_group", "source", "license", "clip_role"])
            writer.writerows(rows)

    def test_empty_checkout_and_generated_reports_stay_empty_on_rerun(self):
        self.put("data/raw/README.md", b"intake instructions")
        self.put("outputs/demo/test.mp4", b"simulator output")
        result = audit(self.root)
        self.assertEqual(result["status"], "awaiting_inputs")
        self.assertEqual(result["folders"]["models"], "absent")
        self.assertEqual(result["inventory"], {})
        self.assertEqual(result["summary"]["usable_boxes"], 0)
        write_report(self.root, result)
        self.assertEqual(json.loads((self.root / REPORT).read_text(encoding="utf-8")), result)
        self.assertEqual(audit(self.root), result)

    def test_skipped_input_directory_is_visible_even_without_media(self):
        link = self.root / "data" / "raw"
        with patch.object(Path, "is_junction", lambda path: path == link):
            result = audit(self.root)
        self.assertEqual(result["status"], "inventory_incomplete")
        self.assertEqual(result["folders"]["data/raw"], "skipped_link")
        self.assertEqual(result["intake_issues"], [{"path": "data/raw", "issue": "skipped_link"}])

    def test_batch_and_evaluation_share_recording_and_preserve_source_evidence(self):
        frame = "data/raw/synthetic/images/train/frame.png"
        held_out = "evaluation/test/still.png"
        for index, path in enumerate([frame, held_out]):
            pixels = np.full((16, 12, 3), index * 80, dtype=np.uint8)
            self.put(path, cv2.imencode(".png", pixels)[1].tobytes())
        self.put("data/raw/synthetic/labels/train/frame.txt", b"0 0.5 0.5 0.5 0.5\n")
        self.put("data/raw/synthetic/classes.txt", b"synthetic-marker\n")
        self.put("models/synthetic.pt", b"fixture bytes only")
        self.put("data/raw/synthetic/LICENSE", b"review copy")
        self.put("data/raw/opaque.zip", b"inventory only")
        self.put("data/videos/broken.mp4", b"synthetic damaged clip")
        self.put("evaluation/runs/train1/train_batch0.jpg", b"training mosaic")
        self.manifest([
            [frame, "", "synthetic-session", "synthetic provider", "test license", ""],
            [held_out, "", "synthetic-session", "", "", ""],
            ["data/videos/broken.mp4", "test", "", "", "", "positive"],
        ])
        result = audit(self.root)
        summary = result["summary"]
        self.assertEqual(result["media"][frame]["split"], "train")
        self.assertEqual(result["media"][held_out]["split"], "test")
        self.assertEqual(summary["cross_split_families"], 1)
        self.assertEqual(summary["box_counts_by_label"], {"synthetic-marker": 1})
        self.assertEqual(summary["media_status"], {"decoded": 2, "corrupt": 1})
        self.assertEqual(summary["declared_test_clip_roles"], {})
        self.assertEqual(result["test_clip_candidates"]["data/videos/broken.mp4"]["split_check"], "unknown")
        self.assertEqual(result["inventory"]["evaluation/runs/train1/train_batch0.jpg"]["kind"], "model_run_artifact")
        self.assertEqual(summary["weight_candidates"], 1)
        self.assertEqual(summary["archives"], 1)
        self.assertEqual(result["inventory"][frame]["source"], "synthetic provider")
        self.assertEqual(result["inventory"][held_out]["license"], "unknown")
        self.assertEqual(result["inventory"]["models/synthetic.pt"]["source"], "unknown")
        self.assertEqual(len(result["inventory"]["models/synthetic.pt"]["sha256"]), 64)
        write_report(self.root, result)

    def test_ambiguous_metadata_stays_unresolved(self):
        path = "data/raw/batch/images/train/one.png"
        duplicate = "data/raw/batch/images/test/two.png"
        self.put(path, b"deliberately corrupt")
        self.put(duplicate, b"another damaged image")
        self.manifest([
            [path, "test", "", "", "", ""],
            [duplicate, "", "session-a", "", "fixture license", ""],
            [duplicate, "", "session-b", "", "another license", ""],
            ["../outside.jpg", "", "", "", "", ""],
        ])
        result = audit(self.root)
        self.assertEqual(result["media"][path]["split"], "unknown")
        self.assertEqual(result["media"][duplicate]["capture_group"], "unknown")
        self.assertEqual(result["inventory"][duplicate]["license"], "unknown")
        codes = {issue["issue"] for issue in result["intake_issues"]}
        self.assertEqual(codes, {"conflicting_splits", "path_does_not_match_an_input",
                                 "duplicate_manifest_entry"})

    def test_coco_sequence_links_training_frames_to_a_declared_test_clip(self):
        batch = "data/raw/synthetic"
        images = []
        for index, split in enumerate(("train", "val")):
            name = f"images/{split}/frame.png"
            pixels = np.full((8, 8, 3), 50 * index, dtype=np.uint8)
            self.put(f"{batch}/{name}", cv2.imencode(".png", pixels)[1].tobytes())
            images.append(dict(id=index, file_name=name, width=8, height=8, seq_id="burst-1", license=9))
        document = {"images": images, "categories": [{"id": 7, "name": "synthetic-marker"}],
                    "annotations": [{"id": 1, "image_id": 0, "category_id": 7, "bbox": [0, 0, 4, 5]}],
                    "licenses": [{"id": 9, "name": "synthetic declaration"}],
                    "info": {"url": "https://example.invalid/synthetic"}}
        self.put(f"{batch}/instances.json", json.dumps(document).encode())
        clip = "data/videos/declared-positive.mp4"
        (self.root / clip).parent.mkdir()
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=64x48:d=0.2",
                        "-c:v", "libx264", str(self.root / clip)], check=True, capture_output=True)
        validation_frame = f"{batch}/{images[1]['file_name']}"
        self.manifest([[validation_frame, "", "same-recording", "", "conflicting declaration", ""],
                       [clip, "", "same-recording", "", "", "positive"]])

        result = audit(self.root)
        self.assertEqual(result["summary"]["media_without_capture_group"], 0)
        self.assertEqual(result["summary"]["declared_test_clip_roles"], {"positive": 1})
        self.assertEqual(result["test_clip_candidates"][clip]["split_check"], "shared_across_splits")
        self.assertEqual(result["relationships"]["split_overlaps"][0]["splits"], ["test", "train", "val"])
        self.assertEqual(result["inventory"][validation_frame]["source"], document["info"]["url"])
        self.assertEqual(result["inventory"][f"{batch}/{images[0]['file_name']}"]["license"], "synthetic declaration")
        self.assertEqual(result["intake_issues"][0]["issue"], "review_license_declarations")


if __name__ == "__main__":
    unittest.main()
