"""Synthetic media integrity and split-leakage fixtures. No wildlife recordings required."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from src.training.media_audit import find_overlap, inspect_media


class SyntheticMediaIntake(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pattern = ((np.indices((8, 9)).sum(axis=0) % 2) * 100 + 45).astype(np.uint8)

    def image(self, name, pixels):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        self.assertTrue(cv2.imwrite(str(path), pixels))

    def test_exact_pixel_and_capture_evidence_connect_split_through_unassigned_path(self):
        paths = ["train/a.png", "unassigned/b.bmp", "unassigned/renamed.png", "test/frame.png", "unrelated.jpg"]
        self.image(paths[0], self.pattern)
        self.image(paths[1], self.pattern)
        shutil.copyfile(self.root / paths[0], self.root / paths[2])
        self.image(paths[3], self.pattern.T)
        self.image(paths[4], np.zeros((30, 20), np.uint8))
        media = inspect_media(self.root, paths)
        self.assertTrue(all(item["status"] == "decoded" for item in media.values()))
        self.assertEqual((media[paths[0]]["width"], media[paths[0]]["height"]), (9, 8))
        media[paths[0]]["split"] = "train"
        media[paths[1]]["capture_group"] = "session-3"
        media[paths[3]].update(split="test", capture_group="session-3")
        media[paths[4]]["split"] = "val"
        report = find_overlap(media)
        self.assertEqual(len(report["duplicates"]), 1)
        self.assertEqual(report["duplicates"][0]["paths"], sorted(paths[:3]))
        self.assertEqual(report["split_overlaps"][0]["splits"], ["test", "train"])
        self.assertEqual(report["split_overlaps"][0]["paths"], sorted(paths[:4]))
        self.assertEqual({edge["by"] for edge in report["split_overlaps"][0]["evidence"]},
                         {"sha256", "pixel_sha256", "capture_group"})
        self.assertIn(paths[4], report["unknown_capture_group"])
        media[paths[3]]["sequence_group"] = "batchA:seq1"
        media[paths[4]]["sequence_group"] = "batchA:seq1"
        linked = find_overlap(media)
        self.assertEqual(linked["split_overlaps"][0]["splits"], ["test", "train", "val"])
        self.assertNotIn(paths[4], linked["unknown_capture_group"])
        self.assertEqual(linked["duplicates"], report["duplicates"])

    def test_visual_candidate_does_not_prove_a_common_capture(self):
        self.image("first.png", self.pattern)
        self.image("second.png", self.pattern + 10)
        media = inspect_media(self.root, ["first.png", "second.png"])
        media["first.png"]["split"] = "train"
        media["second.png"]["split"] = "test"
        report = find_overlap(media)
        self.assertEqual(report["duplicates"], [])
        self.assertEqual(report["split_overlaps"], [])
        self.assertEqual(report["near_matches"][0]["paths"], ["first.png", "second.png"])

    def test_truncated_images_and_missing_file(self):
        for name in ("truncated.jpg", "truncated.png"):
            self.image(name, self.pattern)
            path = self.root / name
            path.write_bytes(path.read_bytes()[:-2])
        media = inspect_media(self.root, ["truncated.png", "truncated.jpg", "missing.jpg", "weights.pt"])
        for name in ("truncated.jpg", "truncated.png"):
            self.assertEqual(media[name]["status"], "corrupt")
            self.assertEqual(len(media[name]["sha256"]), 64)
        self.assertNotIn("weights.pt", media)
        self.assertEqual(media["missing.jpg"]["status"], "unchecked")

    def test_image_header_orientation_and_decoder_limits(self):
        exif = Image.Exif()
        exif[274] = 6
        fixture = Image.fromarray(self.pattern)
        fixture.save(self.root / "oriented.jpg", exif=exif)
        fixture.save(self.root / "burst.gif", save_all=True, append_images=[Image.fromarray(self.pattern + 5)])
        (self.root / "broken.jpg").write_bytes(b"broken JPEG header")
        records = inspect_media(self.root, ["broken.jpg", "burst.gif", "oriented.jpg"])
        self.assertEqual(records["broken.jpg"]["status"], "corrupt")
        self.assertEqual(records["burst.gif"]["status"], "unchecked")
        image = records["oriented.jpg"]
        self.assertEqual((image["status"], image["width"], image["height"], image["exif_orientation"]),
                         ("decoded", 9, 8, 6))
        with patch.object(Image, "MAX_IMAGE_PIXELS", 40):
            limited = inspect_media(self.root, ["oriented.jpg"])
        self.assertEqual(limited["oriented.jpg"]["status"], "unchecked")
        with patch("src.training.media_audit.features.check", return_value=False):
            unsupported = inspect_media(self.root, ["oriented.jpg"])
        self.assertEqual(unsupported["oriented.jpg"]["status"], "unchecked")

    def test_decodes_entire_synthetic_clip_and_detects_damaged_tail(self):
        path = self.root / "synthetic.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=64x48:rate=10:duration=1", "-c:v", "libx264",
                        "-movflags", "+faststart", str(path)], capture_output=True, check=True)
        (self.root / "damaged.mp4").write_bytes(path.read_bytes()[:-100])
        media = inspect_media(self.root, ["synthetic.mp4", "damaged.mp4"])
        clip = media["synthetic.mp4"]
        self.assertEqual(clip["status"], "decoded", clip)
        self.assertEqual((clip["width"], clip["height"], clip["frames"]), (64, 48, 10))
        self.assertEqual(media["damaged.mp4"]["status"], "corrupt")
        with patch("src.training.media_audit._run", side_effect=FileNotFoundError("ffprobe missing")):
            unchecked = inspect_media(self.root, ["synthetic.mp4"])
        self.assertEqual(unchecked["synthetic.mp4"]["status"], "unchecked")
        failed = subprocess.CalledProcessError(1, "ffmpeg", stderr="Unknown decoder 'example'.")
        with patch("src.training.media_audit._run", side_effect=failed):
            unchecked = inspect_media(self.root, ["synthetic.mp4"])
        self.assertEqual(unchecked["synthetic.mp4"]["status"], "unchecked")
