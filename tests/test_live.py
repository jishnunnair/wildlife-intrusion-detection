"""Camera lifecycle regression with synthetic frames and a disposable station."""
import io
import tempfile
import unittest
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from unittest.mock import Mock, patch

import cv2
import numpy as np

from src.backend import demo
from src.backend.analysis import process_next
from src.backend.app import create_app
from src.backend.capture import CameraReader, capture_frames
from src.backend.live import camera_reference, camera_source
from src.backend.media import Problem
from src.backend.notifications import TelegramSender, dispatch_next
from src.backend.overlay import draw_label
from src.backend.store import create_account, database, initialize, ist_time, now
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


class WindowsCaptureTests(unittest.TestCase):
    def test_directshow_opens_at_native_resolution_and_releases_on_read_failure(self):
        # Some Windows OpenCV builds omit optional logging bindings.
        bindings = Mock(spec=["VideoCapture", "CAP_DSHOW", "error"])
        bindings.error = cv2.error
        device = bindings.VideoCapture.return_value
        device.isOpened.return_value = True
        device.read.return_value = False, None
        with patch("src.backend.capture.cv2", bindings), patch("src.backend.capture.os.name", "nt"):
            with self.assertRaises(SystemExit) as failure:
                capture_frames("usb", 0, None, None, Event())
        self.assertEqual(failure.exception.code, 3)
        device.open.assert_called_once_with(0, bindings.CAP_DSHOW)
        device.set.assert_not_called()
        device.release.assert_called_once()


class LabelLayoutTests(unittest.TestCase):
    def test_long_labels_fit_landscape_portrait_and_small_frames(self):
        label = "GREATER ONE-HORNED RHINOCEROS 99% | ID: 123/456 | CRITICAL"
        for height, width in ((360, 640), (640, 180), (32, 48)):
            image = np.zeros((height, width, 3), dtype=np.uint8)
            for baseline in (-8, height + 8):
                with self.subTest(size=(width, height), baseline=baseline), patch("cv2.putText") as draw:
                    draw_label(image, label, width - 1, baseline, (255, 255, 255))
                    _, text, (x, y), font, scale, _, thickness, _ = draw.call_args.args
                    (length, ascent), descent = cv2.getTextSize(text, font, scale, thickness)
                    self.assertGreaterEqual(min(x, y - ascent), 0)
                    self.assertLess(x + length, width)
                    self.assertLess(y + descent, height)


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

    def test_station_telegram_commissions_and_sends_live_and_recorded_evidence_once(self):
        policy = self.home / "test-policy.json"
        policy.write_text(policy.read_text(encoding="utf-8").replace('"external_alerts":false',
                                                                     '"external_alerts":true'), encoding="utf-8")
        sender = TelegramSender("100:fixture-token")
        with patch("src.backend.registry.register_model", return_value=FakeDetector()):
            self.app = create_app(self.home, model_manifest="fake", policy_path=policy,
                                  sender=sender, telegram_chat_id=70)
        self.monitor = self.app.extensions["live_monitor"]
        self.admin = self.login("Admin")
        self.assertIn(b"recipient is unavailable", self.admin.get("/settings/telegram").data)
        with database(self.home) as db:
            account = db.execute("SELECT id FROM account WHERE role='admin'").fetchone()[0]
            db.execute("INSERT INTO recipient VALUES('test-recipient',?,70,70,1,1,1,NULL)", (account,))
        self.assertEqual(self.login("Viewer").get("/settings/telegram").status_code, 403)
        self.assertEqual(self.admin.post("/settings/telegram").status_code, 403)
        self.assertIn(b"Test delivery is required", self.admin.get("/settings/telegram").data)
        demo.build_clips(self.home)
        body = (self.home / "fixtures/positive.mp4").read_bytes()

        def analyze(key, *, approved=False):
            result = self.post(self.admin, "/uploads", request_key=key,
                               private_photo_reviewed="1" if approved else "", masks_reviewed="1",
                               masks="" if approved else "[[[0,0],[0.2,0],[0.2,1],[0,1]]]",
                               file=(io.BytesIO(body), "trail.mp4"))
            self.assertEqual(result.status_code, 303, result.data)
            with patch("src.station.model.Tracker", FakeTracker):
                self.assertTrue(process_next(self.app))
            self.assertIn(b"Completed", self.admin.get(result.location).data)

        with patch("src.backend.notifications.requests.post") as post:
            analyze("before-test")
            self.assertFalse(dispatch_next(self.app))
            with database(self.home) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM incident").fetchone()[0], 1)
                self.assertEqual(db.execute("SELECT count(*) FROM delivery").fetchone()[0], 0)
            post.assert_not_called()
            post.return_value.status_code = 401
            post.return_value.json.return_value = {"ok": False, "error_code": 401}
            denied = self.post(self.admin, "/settings/telegram")
            self.assertEqual(denied.status_code, 502)
            self.assertIn(b"Telegram rejected the bot token", denied.data)
            self.assertIn(b"Test delivery is required", denied.data)
            self.assertFalse(dispatch_next(self.app))
            post.reset_mock()
            post.return_value.status_code = 200
            post.return_value.json.side_effect = [
                {"ok": True, "result": {"message_id": number}} for number in (101, 102, 103)
            ]
            test = self.post(self.admin, "/settings/telegram")
            self.assertEqual(test.status_code, 303)
            test = self.admin.get(test.location)
            self.assertIn(b"Enabled for confirmed High and Critical threats.", test.data)
            self.assertIn(b"Message ID 101", test.data)
            self.assertTrue(post.call_args.args[0].endswith("/sendMessage"))
            self.assertNotIn(b"fixture-token", test.data)
            self.assertEqual(self.post(self.admin, "/settings/telegram").status_code, 409)

            analyze("after-test", approved=True)
            self.assertTrue(dispatch_next(self.app))
            data = post.call_args.kwargs["data"]
            with database(self.home) as db:
                key = db.execute("SELECT e.object_key FROM evidence e JOIN delivery q ON q.incident_id=e.incident_id").fetchone()[0]
            self.assertEqual(post.call_args.kwargs["files"]["photo"][1], (self.home / "evidence" / key).read_bytes())
            for field in ("Uploaded video", "trail.mp4", "Laboratory upload", "Clip time", "Analyzed", "Incident"):
                self.assertIn(field, data["caption"])
            with database(self.home) as db:
                db.execute("UPDATE rule SET level='medium' WHERE level='high'")
            analyze("medium")
            self.assertFalse(dispatch_next(self.app))

            self.monitor.reader = lambda *_: FakeCamera(30, Event())
            self.monitor.tracker = FakeTracker
            result = self.post(self.admin, "/live/cameras", name="Trail camera", location="West gate",
                               kind="usb", reference="0", enabled="1", masks="[[[0,0],[0.2,0],[0.2,1],[0,1]]]")
            self.assertEqual(result.status_code, 303)
            with database(self.home) as db:
                camera = db.execute("SELECT id FROM camera").fetchone()[0]
                db.execute("UPDATE rule SET level='critical' WHERE level='medium'")
            self.assertEqual(self.post(self.admin, "/live/start", camera_id=camera).status_code, 303)
            self.until(lambda: dispatch_next(self.app))
            self.stop()
            self.assertFalse(dispatch_next(self.app))
            self.assertEqual(post.call_count, 3)
            self.assertTrue(post.call_args.args[0].endswith("/sendPhoto"))
            data = post.call_args.kwargs["data"]
            self.assertEqual(data["chat_id"], 70)
            for field in ("DEMO", "CRITICAL", "Live webcam", "elephant", "92.0%", "Trail camera",
                          "West gate", "Observed"):
                self.assertIn(field, data["caption"])
            self.assertNotIn("Clip time", data["caption"])
            photo = post.call_args.kwargs["files"]["photo"][1]
            image = cv2.imdecode(np.frombuffer(photo, np.uint8), cv2.IMREAD_COLOR)
            self.assertLess(int(image[50, 8].max()), 5)

            with database(self.home) as db:
                delivered = db.execute("SELECT incident_id FROM delivery WHERE telegram_message_id=103").fetchone()[0]
                self.assertEqual(db.execute("SELECT count(*) FROM attempt").fetchone()[0], 2)
                self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
            self.assertIn(delivered, data["caption"])
            self.assertIn(b"Telegram message ID 103", self.admin.get(f"/incidents/{delivered}").data)
            with patch("src.backend.registry.register_model", return_value=FakeDetector()):
                restarted = create_app(self.home, model_manifest="fake", policy_path=policy,
                                       sender=sender, telegram_chat_id=70)
                rotated = create_app(self.home, model_manifest="fake", policy_path=policy,
                                     sender=TelegramSender("100:rotated-token"), telegram_chat_id=70)
            with database(self.home) as db:
                self.assertEqual(restarted.config["STATION_TELEGRAM"].commissioned_recipient(db), "test-recipient")
                self.assertIsNone(rotated.config["STATION_TELEGRAM"].commissioned_recipient(db))

    def test_live_preview_filters_boxes_without_filtering_confirmations(self):
        self.assertEqual(ist_time(18 * 3600_000 + 30 * 60_000), "02 Jan 1970, 00:00:00 IST")
        self.monitor.reader = lambda *_: FakeCamera(30, Event())
        self.monitor.tracker = FakeTracker
        self.app.config["DETECTOR"].predict = lambda _: [
            Animal("elephant", 0.64, (0.2, 0.25, 0.4, 0.8), 1),
            Animal("elephant", 0.65, (0.6, 0.25, 0.8, 0.8), 2),
        ]
        self.post(self.admin, "/live/cameras", name="Gate", location="Test", kind="usb", reference="0", enabled="1")
        with database(self.home) as db:
            camera = db.execute("SELECT id FROM camera").fetchone()[0]
        self.assertEqual(self.post(self.admin, "/live/start", camera_id=camera).status_code, 303)
        self.until(self.incident)
        preview = self.admin.get("/api/v1/live/preview", query_string={"run": self.monitor.run_id})
        image = cv2.imdecode(np.frombuffer(preview.data, np.uint8), cv2.IMREAD_COLOR)
        self.assertGreater(image[60, 31].min(), 210)
        self.assertLess(image[60, 95].min(), 100)
        with database(self.home) as db:
            scores = db.execute("SELECT score FROM detection ORDER BY score").fetchall()
            self.assertEqual([r[0] for r in scores], [0.64, 0.65])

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
