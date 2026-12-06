"""Exercise real multipart forms/API, MP4 admission, SQLite, workers and protected media."""
import io
import getpass
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from src.backend import demo, media
from src.backend.__main__ import add_user, bootstrap, recover
from src.backend.analysis import process_next
from src.backend.app import create_app
from src.backend.notifications import LocalSender, TelegramSender, dispatch_next
from src.backend.store import create_account, database, initialize, now, purge_media


class RecordingSender(LocalSender):
    def __init__(self):
        self.messages = []

    def send(self, chat, caption, photo, attempt):
        self.messages.append((chat, caption, photo))
        return super().send(chat, caption, photo, attempt)


class UploadWorkflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        initialize(self.home)
        self.password = "temporary-fixture-operator"
        with database(self.home) as db:
            for role in ("admin", "operator", "viewer"):
                create_account(db, role, self.password, role)
        self.sender = RecordingSender()
        self.app = create_app(self.home, demo_mode=True, sender=self.sender)
        self.app.testing = True
        self.client = self.app.test_client()
        self.login("operator")

    def login(self, role):
        page = self.client.get("/login")
        token = re.search(rb'name="csrf" value="([^"]+)"', page.data)[1].decode()
        result = self.client.post("/login", data={"username": role, "password": self.password, "csrf": token})
        self.assertEqual(result.status_code, 303)
        with self.client.session_transaction() as session:
            self.csrf = session["csrf"]

    def clip(self, case):
        return (self.home / "fixtures" / (case + ".mp4")).read_bytes()

    def submit(self, body, key="request-one", name="observation.mp4", api=True):
        return self.client.post("/api/v1/uploads" if api else "/uploads",
                                data={"file": (io.BytesIO(body), name), "request_key": key, "csrf": self.csrf},
                                headers={"Idempotency-Key": key})

    def counts(self):
        with database(self.home) as db:
            return tuple(db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("incident", "delivery"))

    def positive(self):
        response = self.submit(self.clip("positive"))
        self.assertEqual(response.status_code, 202, response.data)
        self.assertEqual(response.json["state"], "queued")
        run = response.json["run_id"]
        self.assertTrue(process_next(self.app))
        job = self.client.get(response.json["status_url"]).json
        self.assertEqual(job["state"], "completed", job)
        self.assertEqual(len(job["incidents"]), 1)
        return run, job["incidents"][0]

    def test_positive_case_with_evidence_playback_and_matching_notification(self):
        run, incident = self.positive()
        self.assertEqual(self.counts(), (1, 1))
        self.assertTrue(dispatch_next(self.app))
        self.assertFalse(dispatch_next(self.app))
        self.assertFalse(process_next(self.app))
        self.assertEqual(len(self.sender.messages), 1)
        _, caption, photo = self.sender.messages[0]
        for field in (incident, "00:01.400", "Uploaded video", "DEMO", "observation.mp4"):
            self.assertIn(field, caption)
        self.assertIn(incident.encode(), self.client.get("/runs/" + run).data)
        page = self.client.get("/incidents/" + incident)
        self.assertIn(b"Simulated acceptance", page.data)
        self.assertIn(b"#t=1.4", page.data)
        evidence = re.search(rb'src="(/api/v1/evidence/[^"]+)"', page.data)[1].decode()
        video = re.search(rb'src="(/media/uploads/[^#"]+)', page.data)[1].decode()
        with self.client.get(evidence) as jpeg:
            self.assertEqual(jpeg.data, photo)
            self.assertIn("no-store", jpeg.headers["Cache-Control"])
            masked = cv2.imdecode(np.frombuffer(jpeg.data, np.uint8), cv2.IMREAD_COLOR)
            self.assertLess(masked[24, 25].max(), 4)
        with self.client.get(video, headers={"Range": "bytes=0-127"}) as resp:
            self.assertEqual(resp.status_code, 206)
            self.assertIn(b"ftyp", resp.data)
        with database(self.home) as db:
            row = db.execute("SELECT id,object_key FROM upload").fetchone()
            src = self.home / "uploads" / row["object_key"]
            def pixel(path):
                cap = cv2.VideoCapture(str(path))
                try:
                    return int(cap.read()[1][24, 25].max())
                finally:
                    cap.release()
            self.assertGreater(pixel(src), 100)
            self.assertLess(pixel(src.with_suffix(".view.mp4")), 6)
            self.assertEqual(db.execute("SELECT status FROM delivery WHERE incident_id=?", (incident,)).fetchone()[0], "accepted")
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(db.execute("SELECT count(*) FROM audit WHERE action='media_access'").fetchone()[0], 2)
        self.assertEqual(self.app.test_client().get(evidence).status_code, 401)
        self.assertEqual(self.app.test_client().get(video).status_code, 303)

    def test_dashboard_counts_one_encounter_and_links_its_private_delivery(self):
        from flask import template_rendered

        _, incident = self.positive()
        self.assertTrue(dispatch_next(self.app))
        contexts = []
        def capture(sender, template, context, **extra):
            contexts.append(context)

        with template_rendered.connected_to(capture, self.app):
            page = self.client.get("/dashboard")
        self.assertEqual(page.status_code, 200)
        context = contexts[0]
        self.assertEqual(dict(context["totals"]), dict(detections=1, incidents=1, cameras=0, uploads=1))
        self.assertEqual([count for _, count in context["days"]], [0, 0, 0, 0, 0, 0, 1])
        self.assertEqual(context["levels"], {"high": 1})
        self.assertIn(("/incidents/" + incident).encode(), page.data)
        self.assertIsNone(context["regional"])
        self.assertEqual(self.client.get("/admin/alerts").status_code, 403)
        self.login("admin")
        history = self.client.get("/admin/alerts")
        self.assertIn(b"Simulated acceptance", history.data)
        self.assertIn(("/incidents/" + incident).encode(), history.data)

    def test_negative_through_html_and_invalid_operator_feedback(self):
        upload_page = self.client.get("/")
        self.assertIn(b'action="/uploads" enctype="multipart/form-data"', upload_page.data)
        page = self.submit(self.clip("negative"), api=False)
        self.assertEqual(page.status_code, 303, page.data)
        self.assertIn(b"Queued", self.client.get(page.location).data)
        process_next(self.app)
        self.assertIn(b"zero qualifying incidents", self.client.get(page.location).data)
        self.assertFalse(dispatch_next(self.app))
        invalid = self.submit(b"renamed text", key="invalid", api=False)
        self.assertEqual(invalid.status_code, 415)
        self.assertIn(b'role="alert"', invalid.data)
        self.assertIn(b"Choose an MP4 file encoded with H.264", invalid.data)
        self.assertEqual(self.counts(), (0, 0))
        self.assertEqual(list((self.home / "staging").iterdir()), [])

    def test_retry_conflict_and_deliberate_resubmission(self):
        body = self.clip("positive")
        first = self.submit(body).json
        self.assertEqual(self.submit(body).json["run_id"], first["run_id"])
        self.assertEqual(self.submit(self.clip("negative")).status_code, 409)
        second = self.submit(body, key="another-submission").json
        self.assertNotEqual(first["run_id"], second["run_id"])
        for _ in range(2):
            process_next(self.app)
            dispatch_next(self.app)
        self.assertEqual(self.counts(), (2, 2))

    def test_corrupt_empty_codec_size_and_nonfixture_validation(self):
        body = self.clip("positive")
        for data, code in ((b"", "EMPTY"), (body[:256], "VIDEO_DAMAGED"), (b"text", "VIDEO_FORMAT")):
            with self.subTest(code=code):
                self.assertEqual(self.submit(data).json["error"]["code"], code)
        with patch.object(media, "LIMIT", 500):
            self.assertEqual(self.submit(body).status_code, 413)
        video = self.home / "different.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(self.home / "fixtures/positive.mp4"),
                        "-c:v", "mpeg4", str(video)], check=True)
        self.assertEqual(self.submit(video.read_bytes()).json["error"]["code"], "VIDEO_CODEC")
        self.assertEqual(self.submit(body + b"Other bytes").json["error"]["code"], "FIXTURE_ONLY")
        self.assertEqual(self.counts(), (0, 0))
        self.assertFalse(process_next(self.app))
        self.assertFalse(list((self.home / "uploads").iterdir()))

    def test_viewer_csrf_session_revocation_and_send_time_authorization(self):
        self.positive()
        self.login("viewer")
        self.assertEqual(self.submit(self.clip("positive")).status_code, 403)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.post("/logout").status_code, 403)
        with database(self.home) as db:
            db.execute("UPDATE account SET enabled=0 WHERE username IN ('admin','viewer')")
        self.assertEqual(self.client.get("/api/v1/runs/x").status_code, 401)
        dispatch_next(self.app)
        self.assertFalse(self.sender.messages)
        with database(self.home) as db:
            self.assertEqual(db.execute("SELECT status FROM delivery").fetchone()[0], "suppressed")

    def test_expiry_and_private_byte_removal(self):
        _, incident = self.positive()
        with database(self.home) as db:
            evidence = db.execute("SELECT id FROM evidence").fetchone()[0]
            upload = db.execute("SELECT id FROM upload").fetchone()[0]
            for kind in ("upload", "evidence"):
                db.execute(f"UPDATE {kind} SET expires_ms=?", (now() - 50,))
        self.assertEqual(self.client.get("/api/v1/evidence/" + evidence).status_code, 410)
        self.assertEqual(self.client.get("/media/uploads/" + upload).status_code, 410)
        purge_media(self.home)
        for folder in ("uploads", "evidence"):
            self.assertEqual(list((self.home / folder).iterdir()), [])
        self.assertIn(b"retention elapsed", self.client.get("/incidents/" + incident).data)

    def test_regular_mode_blocks_fixtures_and_inference(self):
        station = self.home / "station"
        self.app = create_app(station)
        with database(station) as db:
            create_account(db, "operator", self.password, "operator")
        self.client = self.app.test_client()
        self.login("operator")
        self.assertEqual(self.client.get("/fixtures/positive.mp4").status_code, 404)
        resp = self.submit(self.clip("positive"))
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(resp.json["error"]["code"], "MODEL_UNAVAILABLE")
        with database(station) as db:
            for table in ("model", "recipient", "run", "incident", "delivery"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    def test_duration_and_resolution_limits_before_admission(self):
        for spec, code in (("64x64:r=1/601", "VIDEO_DURATION"), ("1936x64:r=5", "VIDEO_SIZE")):
            path = self.home / "limits.mp4"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                            "color=s=" + spec, "-frames:v", "1", "-c:v", "libx264", str(path)], check=True)
            response = self.submit(path.read_bytes())
            self.assertEqual(response.json["error"]["code"], code)
        self.assertEqual(self.counts(), (0, 0))
        self.assertFalse(process_next(self.app))

    def test_ineligible_samples_cannot_confirm(self):
        job = self.submit(self.clip("positive")).json
        with database(self.home) as db:
            db.execute("UPDATE run SET zone_json='[[0,0],[0.8,0],[0.8,1],[0,1]]'")

        def script(case, slot):
            if slot < 5 or slot == 14:
                return [("track", 0, 0.94, demo.BOX)]
            if slot == 5:
                return [("track", 0, 0.79, demo.BOX)]
            if slot == 6:
                return [("track", 99, 0.99, demo.BOX)]
            if slot == 7:
                return [("track", 0, 0.99, (0.9, 0.1, 1, 0.8))]
            return []

        with patch.object(demo, "observations", script):
            process_next(self.app)
        self.assertEqual(self.client.get(job["status_url"]).json["state"], "completed")
        self.assertEqual(self.counts(), (0, 0))

    def test_first_launch_accounts_and_session_expiration(self):
        first_home = self.home / "first-launch"
        initialize(first_home)
        with patch("builtins.input", return_value="owner"), patch.object(getpass, "getpass", return_value=self.password):
            bootstrap(first_home)
        with patch("builtins.input", side_effect=["owner", "newoperator"]), patch.object(getpass, "getpass", return_value=self.password):
            add_user(first_home, "operator")
        with database(first_home) as db:
            user = db.execute("SELECT role,password_hash FROM account WHERE username='newoperator'").fetchone()
            self.assertEqual(user["role"], "operator")
            self.assertTrue(user["password_hash"].startswith("scrypt:"))
        with database(self.home) as db:
            db.execute("UPDATE session SET expires_ms=?", (now() - 1,))
        self.assertEqual(self.client.get("/api/v1/runs/x").status_code, 401)

    def test_decision_and_intent_roll_back_together(self):
        job = self.submit(self.clip("positive")).json
        with database(self.home) as db:
            db.execute("CREATE TRIGGER test_fault BEFORE INSERT ON delivery BEGIN "
                       "SELECT RAISE(ABORT,'test write failure'); END")
        with self.assertLogs("src.backend.analysis", level="ERROR"):
            process_next(self.app)
        self.assertEqual(self.client.get(job["status_url"]).json["state"], "failed")
        self.assertEqual(self.counts(), (0, 0))
        recover(self.home)
        self.assertFalse(list((self.home / "evidence").iterdir()))
        with database(self.home) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM detection").fetchone()[0], 0)

    def test_missing_image_preserves_case_and_text_fallback(self):
        _, incident = self.positive()
        with database(self.home) as db:
            key = db.execute("SELECT object_key FROM evidence").fetchone()[0]
        (self.home / "evidence" / key).unlink()
        self.assertIn(b"evidence file is unavailable", self.client.get("/incidents/" + incident).data)
        dispatch_next(self.app)
        _, caption, photo = self.sender.messages[0]
        self.assertIn(incident, caption)
        self.assertIn("Evidence image unavailable", caption)
        self.assertIsNone(photo)

    def test_restart_preserves_queue_and_ambiguous_send(self):
        self.positive()
        other = self.submit(self.clip("negative"), key="new").json
        with database(self.home) as db:
            db.execute("UPDATE delivery SET status='leased'")
        recover(self.home)
        self.assertTrue(process_next(self.app))
        self.assertEqual(self.client.get(other["status_url"]).json["state"], "completed")
        self.assertFalse(dispatch_next(self.app))
        with database(self.home) as db:
            self.assertEqual(db.execute("SELECT status FROM delivery").fetchone()[0], "uncertain")

    def test_telegram_adapter_constructs_photo_and_honors_retry(self):
        self.positive()
        self.app.config["SENDER"] = TelegramSender("fixture-token")
        with patch("src.backend.notifications.requests.post") as post:
            post.return_value.ok = False
            post.return_value.status_code = 429
            post.return_value.json.return_value = {"error_code": 429, "parameters": {"retry_after": 30}}
            dispatch_next(self.app)
            self.assertFalse(dispatch_next(self.app))
            self.assertTrue(post.call_args.args[0].endswith("/sendPhoto"))
            self.assertTrue(post.call_args.kwargs["files"]["photo"][1].startswith(b"\xff\xd8"))
            with database(self.home) as db:
                delivery = db.execute("SELECT * FROM delivery").fetchone()
                self.assertEqual(delivery["status"], "retry")
                self.assertIn(delivery["incident_id"], post.call_args.kwargs["data"]["caption"])
                self.assertGreater(delivery["next_attempt_ms"], now() + 29_000)
                db.execute("UPDATE delivery SET next_attempt_ms=0")
            post.return_value.ok = True
            post.return_value.status_code = 200
            post.return_value.json.return_value = {"ok": True, "result": {"message_id": 42}}
            dispatch_next(self.app)
            with database(self.home) as db:
                self.assertEqual(tuple(db.execute("SELECT status,telegram_message_id FROM delivery").fetchone()), ("accepted", 42))
