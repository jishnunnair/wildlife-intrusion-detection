"""Camera lifecycle regression with synthetic frames and a disposable station."""
import tempfile
import unittest
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from unittest.mock import patch

import cv2
import numpy as np

from src.backend.app import create_app
from src.backend.capture import CameraReader
from src.backend.live import camera_reference, camera_source
from src.backend.media import Problem
from src.backend.store import create_account, database, initialize, now
from src.station.model import Animal


class FakeDetector:
    names = ["elephant"]
    sha = "a" * 64

    def predict(self, _):
        return [Animal("elephant", 0.92, (0.3, 0.2, 0.8, 0.8), 1)]


class FakeTracker:
    def update(self, animals, *_):
        return animals


class FakeCamera:
    def __init__(self, limit, finished):
        self.limit, self.finished = limit, finished

    def __enter__(self):
        self.frames = 0
        self.due = monotonic()
        self.active = True
        return self

    def __exit__(self, *_):
        self.finished.set()

    def read(self):
        if self.frames == self.limit:
            self.active = False
            return None
        if monotonic() < self.due:
            return None
        self.frames += 1
        self.due += 0.22
        return monotonic(), now(), np.full((120, 160, 3), 220, dtype=np.uint8)


def blocked_camera(*_):
    sleep(30)


class CameraTests(unittest.TestCase):
    def setUp(self):
        self.private = tempfile.TemporaryDirectory()
        self.addCleanup(self.private.cleanup)
        self.home = Path(self.private.name)
        initialize(self.home)
        with database(self.home) as db:
            create_account(db, "Admin", "local-test-password", "admin")
            create_account(db, "Viewer", "local-test-password", "viewer")

        def register(home, _):
            with database(home) as db:
                db.execute("INSERT INTO model VALUES(?, 'Lab model', ?, '', '', '')",
                           (FakeDetector.sha, FakeDetector.sha))
                db.execute("INSERT INTO taxon VALUES('wildlife62-elephant','elephant','wildlife')")
                db.execute("INSERT INTO model_class VALUES(?,0,'elephant','wildlife62-elephant')", (FakeDetector.sha,))
            return FakeDetector()

        policy = self.home / "test-policy.json"
        policy.write_text('{"critical":[],"medium":[],"high":["elephant"],"excluded_from_alerts":[],'
                          '"min_score":0.6,"external_alerts":false}', encoding="utf-8")
        with patch("src.backend.registry.register_model", side_effect=register):
            self.app = create_app(self.home, model_manifest="fake", policy_path=policy)
        self.monitor = self.app.extensions["live_monitor"]
        self.addCleanup(self.stop)
        self.admin = self.login("Admin")

    def login(self, name):
        client = self.app.test_client()
        client.get("/login")
        self.post(client, "/login", username=name, password="local-test-password")
        return client

    def post(self, client, path, **fields):
        with client.session_transaction() as current:
            csrf = current["csrf"]
        return client.post(path, data={"csrf": csrf, **fields})

    def stop(self):
        if thread := self.monitor.stop():
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive())

    def until(self, condition, timeout=7):
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            if result := condition():
                return result
            sleep(0.05)
        self.fail("Timed out waiting for camera state")

    def incident(self):
        with database(self.home) as db:
            return db.execute("SELECT id FROM incident").fetchone()

    def test_reconnect_resets_votes_and_history_preserves_source(self):
        released = [Event(), Event()]
        cameras = iter([FakeCamera(5, released[0]), FakeCamera(30, released[1])])
        self.monitor.reader = lambda *_: next(cameras)
        self.monitor.tracker = FakeTracker
        result = self.post(self.admin, "/live/cameras", name="Test camera", location="Test site",
                           kind="usb", reference="0", enabled="1", masks="[[[0,0],[0.2,0],[0.2,1],[0,1]]]")
        self.assertEqual(result.status_code, 303)
        with database(self.home) as db:
            camera = db.execute("SELECT id,revision FROM camera").fetchone()
        self.assertEqual(self.post(self.admin, "/live/start", camera_id=camera["id"]).status_code, 303)
        self.assertEqual(self.post(self.admin, "/live/start", camera_id=camera["id"]).status_code, 409)
        self.assertTrue(released[0].wait(4))
        self.until(lambda: self.monitor.status()[1] == "reconnecting")
        self.assertIsNone(self.incident())
        self.until(lambda: self.monitor.status()[1] == "live")
        self.assertIsNone(self.incident(), "Reconnected frames must not finish an earlier vote window")
        incident = self.until(self.incident)["id"]
        with database(self.home) as db:
            evidence = db.execute("SELECT id FROM evidence WHERE incident_id=?", (incident,)).fetchone()["id"]
            row = db.execute("SELECT observed_ms,track_key FROM detection").fetchone()
            self.assertGreater(row["observed_ms"], 0)
            self.assertEqual(row["track_key"], "2/1")
            self.assertEqual(db.execute("SELECT count(*) FROM delivery").fetchone()[0], 0)
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
        jpeg = self.admin.get(f"/api/v1/evidence/{evidence}")
        self.assertEqual(jpeg.status_code, 200)
        image = cv2.imdecode(np.frombuffer(jpeg.data, np.uint8), cv2.IMREAD_COLOR)
        self.assertLess(int(image[50, 8].max()), 5)
        jpeg.close()
        self.assertIn(b"Live camera", self.admin.get(f"/incidents/{incident}").data)
        self.assertIn(b"elephant", self.admin.get("/live").data)
        view = self.app.test_client()
        self.assertEqual(view.get("/api/v1/live/preview").status_code, 401)
        run_id = self.monitor.status()[0]
        self.assertEqual(self.post(self.login("Viewer"), "/live/stop", run_id=run_id).status_code, 403)
        self.assertEqual(self.post(self.admin, "/live/stop", run_id=run_id).status_code, 303)
        self.assertTrue(released[1].wait(4))
        self.until(lambda: self.monitor.status()[1] == "stopped")
        self.stop()
        self.assertEqual(self.post(self.admin, f"/live/cameras/{camera['id']}", name="Renamed",
                                   location="New site", kind="usb", reference="0", enabled="1",
                                   revision=camera["revision"]).status_code, 303)
        self.assertIn(b"Test camera", self.admin.get(f"/incidents/{incident}").data)

    def test_rtsp_source_stays_in_host_environment(self):
        ref = camera_reference("rtsp", "WILDLIFE_RTSP_TEST")
        with patch.dict("os.environ", {ref: "rtsp://user:password@camera.example/stream"}):
            self.assertTrue(camera_source({"kind": "rtsp", "locator_ref": ref}).startswith("rtsp://"))
        with self.assertRaises(Problem):
            camera_reference("rtsp", "rtsp://camera.example/stream")

    def test_capture_child_releases_when_native_read_is_stuck(self):
        reader = CameraReader("usb", 0, target=blocked_camera)
        before = monotonic()
        with reader:
            self.assertTrue(reader.active)
        self.assertLess(monotonic() - before, 5)
