"""Regional integration tests using temporary SQLite stores and a mocked Bot API."""
import io
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

import cv2
import numpy as np

from src.backend import demo, media
from src.backend.evidence import annotate_evidence
from src.backend.analysis import EncounterWindow, process_next, record
from src.backend.app import create_app
from src.backend.notifications import TelegramSender
from src.backend.regional import dispatch_regional, enqueue_incident, recover_deliveries
from src.backend.regional_admin import PAGES
from src.backend.regional_bot import BotError, RegionalBot
from src.backend.store import ROOT, create_account, database, initialize, now
from test_live import FakeCamera, FakeDetector, FakeTracker


class RegionalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        initialize(self.home)
        self.sender = TelegramSender("100:test-token")
        self.bot = RegionalBot(self.home, self.sender.token)
        self.bot.prepare()
        self.api = Mock(return_value={})
        self.bot.call = self.api
        self.update = 0
        with database(self.home) as db:
            self.admin_id = create_account(db, "admin", "example-password", "admin")
            create_account(db, "viewer", "example-password", "viewer")
            db.execute("INSERT INTO taxon VALUES('wildlife62-elephant','elephant','wildlife')")
            db.execute("INSERT INTO model VALUES('model','Model',?,'','','')", ("b" * 64,))
            db.execute("""
                INSERT INTO camera(id,site_id,name,location,kind,locator_ref,zone_json,masks_json,enabled)
                VALUES('cam',1,'Gate camera','Gate','usb','0','[]','[]',1),
                      ('cam2',1,'Road camera','Road','usb','1','[]','[]',1)
            """)
            db.execute("INSERT INTO camera_region VALUES('cam',1),('cam2',1)")
            db.execute("UPDATE regional_settings SET alerts=1 WHERE id=1")
            db.execute("""
                INSERT INTO run(id,site_id,camera_id,requested_by,model_id,mode,source_name,source_location,
                                zone_json,masks_json,settings_json,state,created_ms)
                VALUES('run',1,'cam',?,'model','lab','Gate camera','Gate',
                       '[[0,0],[1,0],[1,1],[0,1]]','[[[0,0],[0.3,0],[0.3,1],[0,1]]]','{}','running',?)
            """, (self.admin_id, now()))
        self.app = create_app(self.home, regional_sender=self.sender)
        self.app.config["REGIONAL_INCIDENT_ALERTS"] = True

    def telegram(self, chat, action="/start", *, kind="private", sender=None, update_id=None):
        self.update += 1
        owner = {"id": chat if sender is None else sender}
        message = {"chat": {"id": chat, "type": kind}, "message_id": self.update}
        update = {"update_id": self.update if update_id is None else update_id}
        if action.startswith("/"):
            update["message"] = {**message, "from": owner, "text": action}
        else:
            update["callback_query"] = {"id": str(self.update), "from": owner, "message": message, "data": action}
        self.bot.handle(update)
        return self.api.call_args.kwargs if self.api.call_args else {}

    def join(self, chat, *regions):
        self.telegram(chat)
        self.telegram(chat, "consent")
        for region in regions:
            self.telegram(chat, f"join:{region}")

    def login(self, name="admin"):
        client = self.app.test_client()
        client.get("/login")
        self.assertEqual(self.post(client, "/login", username=name, password="example-password").status_code, 303)
        return client

    def post(self, client, path, **values):
        with client.session_transaction() as session:
            csrf = session["csrf"]
        return client.post(path, data={"csrf": csrf, **values})

    def encounter(self, track="track", level="high"):
        frame = np.full((100, 150, 3), 220, dtype=np.uint8)
        rule = {"name": "elephant", "taxon_id": "wildlife62-elephant", "level": level, "min_score": 0.5}
        with database(self.home) as db:
            run = db.execute("SELECT * FROM run WHERE id='run'").fetchone()
            observation = (track, 0, 0.93, (0.5, 0.1, 0.9, 0.8))
            detector = EncounterWindow(run, {0: rule})
            for slot in range(8):
                for first, obs, chosen in detector.advance(slot, slot * 200, [observation]):
                    record(db, self.home, run, frame, slot * 200, first, obs, chosen,
                           observed=now(), regional_notify=True,
                           regional_test_only=self.app.config["REGIONAL_TEST_ONLY"])

    def deliveries(self):
        with database(self.home) as db:
            return [tuple(r) for r in db.execute("""
                SELECT s.chat_id,q.status FROM regional_delivery q JOIN subscriber s ON s.id=q.subscriber_id
                ORDER BY q.id
            """)]

    def test_private_registration_consent_navigation_and_multiple_regions(self):
        self.telegram(999, kind="group")
        self.telegram(998, sender=997)
        self.assertIn("My Regions", str(self.telegram(101)["reply_markup"]))
        with database(self.home) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM subscriber").fetchone()[0], 0)
        self.assertIn("store your private", self.telegram(101, "districts:0")["text"])
        self.assertIn("Kerala", str(self.telegram(101, "consent")["reply_markup"]))
        self.assertIn("Pathanamthitta", str(self.telegram(101, "districts:32:0")["reply_markup"]))
        self.assertNotIn("Pathanamthitta", str(self.telegram(101, "districts:33:0")["reply_markup"]))
        chooser = str(self.telegram(101, "regions:1:0")["reply_markup"])
        self.assertIn("Malayalappuzha", chooser)
        self.assertIn("Cheenkalthadam", chooser)
        self.assertNotIn("Mannar Colony", chooser)
        self.assertIn("Confirm region", str(self.telegram(101, "region:1")["reply_markup"]))
        self.telegram(101, "join:1")
        self.telegram(101, "join:2")
        self.telegram(101, "join:2", update_id=self.update)
        my_regions = str(self.telegram(101, "subs:0")["reply_markup"])
        self.assertIn("Malayalappuzha", my_regions)
        self.assertIn("Cheenkalthadam", my_regions)
        self.telegram(101, "leave:1")
        self.assertNotIn("Malayalappuzha", str(self.telegram(101, "subs:0")["reply_markup"]))
        self.assertIn("Disable Alerts", str(self.telegram(101, "settings")["reply_markup"]))
        self.telegram(101, "pause")
        self.assertIn("Enable Alerts", str(self.telegram(101, "settings")["reply_markup"]))
        self.telegram(101, "resume")
        self.telegram(101, "revoke")
        with database(self.home) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM subscription").fetchone()[0], 0)
            self.assertIsNone(db.execute("SELECT consent_ms FROM subscriber").fetchone()[0])

    def test_confirmed_camera_alert_isolated_deduplicated_and_masked(self):
        self.join(101, 1, 2)
        self.join(102, 2)
        self.telegram(103)
        self.encounter(level="medium")
        self.assertFalse(self.deliveries())
        self.encounter("high", "high")
        with database(self.home) as db:
            row = db.execute("SELECT * FROM regional_message").fetchone()
            run = db.execute("SELECT * FROM run").fetchone()
            enqueue_incident(db, run, row["incident_id"], now(), now(), {"name": "elephant", "level": "high"}, 0.93)
        self.assertEqual(self.deliveries(), [(101, "pending")])
        with patch("src.backend.notifications.requests.post") as api:
            api.return_value.status_code = 200
            api.return_value.json.return_value = {"ok": True, "result": {"message_id": 321}}
            self.assertTrue(dispatch_regional(self.app))
            self.assertFalse(dispatch_regional(self.app))
        args, kwargs = api.call_args
        self.assertTrue(args[0].endswith("/sendPhoto"))
        caption = kwargs["data"]["caption"]
        for part in ("DEMO", "HIGH", "elephant", "93.0%", "Pathanamthitta / Malayalappuzha",
                     "Gate camera", "Observed", "Keep your distance", row["incident_id"]):
            self.assertIn(part, caption)
        image = cv2.imdecode(np.frombuffer(kwargs["files"]["photo"][1], np.uint8), cv2.IMREAD_COLOR)
        self.assertLess(image[:, :35].max(), 12)
        self.assertGreater(image[:, -20:].mean(), 150)
        self.assertEqual(self.deliveries(), [(101, "accepted")])

    def test_ordinary_regional_delivery_withholds_unmasked_camera_pixels(self):
        self.join(101, 1)
        with database(self.home) as db:
            db.execute("UPDATE run SET masks_json='[]', settings_json=?", ('{"photo_evidence":true,"private_photo_reviewed":true}',))
        self.encounter()
        with patch.object(self.sender, "send", return_value=("accepted", 9, "Accepted", 200, None)) as send:
            self.assertTrue(dispatch_regional(self.app))
        image = cv2.imdecode(np.frombuffer(send.call_args.args[2], np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual(int(image[100, 100].max()), 0)

    def test_camera_without_privacy_masks_cannot_send_evidence(self):
        self.join(101, 1)
        with database(self.home) as db:
            db.execute("UPDATE run SET masks_json='[]'")
        self.encounter()
        with patch.object(self.sender, "send") as send:
            self.assertTrue(dispatch_regional(self.app))
            send.assert_not_called()
        self.assertEqual(self.deliveries(), [(101, "failed")])
        with database(self.home) as db:
            self.assertEqual(db.execute("SELECT detail FROM regional_delivery").fetchone()[0],
                             "Camera privacy masks are required")

    def test_polling_cursor_resumes_and_conflict_pauses_delivery(self):
        self.join(101, 1)
        self.encounter()
        restarted = RegionalBot(self.home, self.sender.token)
        restarted.prepare()
        self.app.config["REGIONAL_POLL_READY"] = restarted.ready
        offsets = []

        def poll(method, **data):
            if method != "getUpdates":
                return True
            offsets.append(data["offset"])
            if len(offsets) == 1:
                return []
            raise BotError(409)

        restarted.call = Mock(side_effect=poll)
        with self.assertLogs(level="ERROR"):
            restarted.poll(Event())
        self.assertEqual(offsets, [self.update + 1] * 2)
        self.assertFalse(restarted.ready.is_set())
        with patch.object(self.sender, "send") as send:
            self.assertFalse(dispatch_regional(self.app))
            send.assert_not_called()

    def test_unsubscribe_rejoin_cannot_restore_queued_alert(self):
        self.join(101, 1)
        self.encounter()
        self.telegram(101, "leave:1")
        self.telegram(101, "join:1")
        self.assertEqual(self.deliveries(), [(101, "suppressed")])
        with patch.object(self.sender, "send") as send:
            self.assertFalse(dispatch_regional(self.app))
            send.assert_not_called()

    def test_retry_after_blocked_users_and_interrupted_send(self):
        self.join(101, 1)
        self.encounter()
        with patch.object(self.sender, "send", return_value=("retry", None, "Rate limited", 429, 15)):
            self.assertTrue(dispatch_regional(self.app))
            self.assertFalse(dispatch_regional(self.app))
        initialize(self.home)
        self.assertEqual(self.deliveries(), [(101, "retry")])
        with database(self.home) as db:
            self.assertGreater(db.execute("SELECT due_ms FROM regional_delivery").fetchone()[0], now() + 10_000)
            db.execute("UPDATE regional_delivery SET due_ms=0")
            db.execute("UPDATE regional_settings SET next_send_ms=0")
            db.execute("UPDATE subscriber SET next_send_ms=0")
        with patch.object(self.sender, "send", return_value=("failed", None, "Private chat blocked", 403, None)):
            self.assertTrue(dispatch_regional(self.app))
        self.encounter("blocked")
        self.assertEqual(self.deliveries(), [(101, "failed")])
        self.telegram(101)
        self.encounter("reopened")
        with database(self.home) as db:
            delivery = db.execute("SELECT id FROM regional_delivery WHERE status='pending'").fetchone()[0]
            db.execute("UPDATE regional_delivery SET status='leased',lease_until_ms=? WHERE id=?", (now() + 10_000, delivery))
            db.execute("INSERT INTO regional_attempt(delivery_id,sequence_no,started_ms) VALUES(?,1,?)", (delivery, now()))
            recover_deliveries(db, now(), interrupted=True)
        self.assertEqual(self.deliveries(), [(101, "failed"), (101, "uncertain")])
        self.assertFalse(dispatch_regional(self.app))

    def test_withdraw_during_network_rejection_suppresses_retry(self):
        self.join(101, 1)
        self.encounter()

        def reject_after_withdrawal(*_):
            self.telegram(101, "revoke")
            self.join(101, 1)
            return "retry", None, "Connection timed out", None, 2

        with patch.object(self.sender, "send", side_effect=reject_after_withdrawal):
            self.assertTrue(dispatch_regional(self.app))
        self.assertEqual(self.deliveries(), [(101, "suppressed")])

    def test_admin_roles_region_and_camera_management(self):
        admin, viewer = self.login(), self.login("viewer")
        for section in PAGES:
            path = "/admin" if section == "overview" else "/admin/" + section
            self.assertEqual(admin.get(path).status_code, 200, path)
            self.assertEqual(viewer.get(path).status_code, 403, path)
        self.assertEqual(self.post(viewer, "/admin/districts", name="Other", active="1").status_code, 403)
        self.assertEqual(admin.post("/admin/districts", data={"name": "Other"}).status_code, 403)
        self.assertEqual(self.post(admin, "/admin/districts", state="32", district="560", active="1").status_code, 303)
        self.assertEqual(self.post(admin, "/admin/regions", name="Hill", state="32", district="2", active="1",
                                   notifications="1").status_code, 303)
        self.assertEqual(self.post(admin, "/admin/cameras", id="cam2", state="32", district="2", region="4").status_code, 303)
        self.join(101, 1)
        self.encounter(level="critical")
        self.assertEqual(self.post(admin, "/admin/regions", id="1", name="Malayalappuzha",
                                   active="1").status_code, 303)
        self.assertEqual(self.deliveries(), [(101, "suppressed")])
        with database(self.home) as db:
            self.assertEqual(db.execute("SELECT region_id FROM camera_region WHERE camera_id='cam2'").fetchone()[0], 4)
            self.assertEqual(db.execute("SELECT count(*) FROM pragma_foreign_key_check").fetchone()[0], 0)

    def test_location_validation_and_protected_deletion(self):
        admin, viewer = self.login(), self.login("viewer")
        self.assertEqual(self.post(admin, "/admin/districts", state="33", district="560").status_code, 422)
        self.assertEqual(self.post(admin, "/admin/regions", state="33", district="1", name="Hill").status_code, 422)
        self.assertEqual(self.post(admin, "/admin/cameras", id="cam", state="33", district="1", region="1").status_code, 422)
        preview = "/admin/regions?delete_id=1"
        self.assertEqual(viewer.get(preview).status_code, 403)
        self.assertIn(b"Delete Malayalappuzha?", admin.get(preview).data)

        def remove(section, target, confirmation):
            return self.post(admin, "/admin/" + section, action="delete", id=target, confirm_id=confirmation)

        self.assertEqual(remove("regions", "1", "3").status_code, 422)
        self.assertEqual(remove("regions", "1", "1").status_code, 409)  # camera
        self.assertEqual(remove("districts", "1", "1").status_code, 409)  # children
        self.join(101, 2)
        self.assertEqual(remove("regions", "2", "2").status_code, 409)  # subscription
        self.assertEqual(remove("regions", "3", "3").status_code, 303)
        self.assertEqual(self.post(admin, "/admin/districts", state="32", district="560", active="1").status_code, 303)
        self.assertEqual(self.post(admin, "/admin/regions", state="32", district="2", name="Hill", active="1").status_code, 303)
        self.assertIn("unavailable", self.telegram(101, "join:3")["text"])
        self.assertEqual(remove("regions", "4", "4").status_code, 303)
        self.assertEqual(remove("districts", "2", "2").status_code, 303)
        with database(self.home) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM camera_region").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM subscription").fetchone()[0], 1)
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())

    def test_historical_regions_and_contextual_back_links(self):
        client = self.station_uploads()
        self.assertEqual(self.submit_clip(client, state="33").status_code, 422)
        self.assertEqual(self.submit_clip(client, state="").status_code, 422)
        self.assertEqual(self.submit_clip(client).status_code, 303)
        self.assertEqual(self.submit_clip(client, state="33").status_code, 409)
        self.process_upload()
        with database(self.home) as db:
            db.execute("DELETE FROM camera_region")
            run, location = db.execute("SELECT id,source_location FROM run WHERE upload_region_id=1").fetchone()
            self.assertEqual(location, "Kerala / Pathanamthitta / Malayalappuzha")
            incident = db.execute("SELECT id FROM incident").fetchone()[0]
        conflict = self.post(client, "/admin/regions", action="delete", id="1", confirm_id="1")
        self.assertEqual(conflict.status_code, 409)
        self.assertIn(b'Back to regions', conflict.data)
        case = "/incidents/" + incident
        self.assertIn(('/runs/' + run).encode(), client.get(case).data)
        self.assertIn(b'Back to processing status', client.get(case).data)
        self.assertIn(b'/admin/alerts?page=2', client.get(case + "?origin=alerts&page=2").data)
        self.assertIn(b'Back to dashboard', client.get(case + "?origin=dashboard").data)
        self.assertNotIn(b'example.invalid', client.get(case + "?origin=https://example.invalid").data)
        preview = self.post(client, "/admin/broadcasts", action="preview", audience="regions", region="2", message="Exercise")
        self.assertIn(b'Back to Broadcast Centre', client.get(preview.location).data)
        self.assertEqual(self.post(client, "/admin/regions", action="delete", id="2", confirm_id="2").status_code, 409)

    def test_legacy_districts_migrate_without_guessing_ambiguous_names(self):
        legacy = self.home / "legacy-v3"
        legacy.mkdir()
        with database(legacy) as db:
            for filename in ("schema.sql", "regional.sql", "regional_uploads.sql"):
                db.executescript((ROOT / "database" / filename).read_text(encoding="utf-8"))
            db.execute("INSERT INTO district(id,name) VALUES(5,'Local test district'),(6,'Bilaspur')")
            db.execute("INSERT INTO region(id,district_id,name) VALUES(8,5,'River')")
            db.execute("INSERT INTO subscriber(id,chat_id) VALUES('existing',101)")
            db.execute("INSERT INTO subscription VALUES('existing',8)")
        initialize(legacy)
        initialize(legacy)
        with database(legacy) as db:
            self.assertEqual([tuple(r) for r in db.execute("SELECT id,official_id FROM district ORDER BY id")],
                             [(1, 564), (5, None), (6, None)])
            self.assertEqual(tuple(db.execute("SELECT * FROM subscription").fetchone()), ("existing", 8))
            self.assertEqual(db.execute("SELECT count(*) FROM indian_state").fetchone()[0], 36)
            self.assertEqual(db.execute("SELECT count(*) FROM official_district").fetchone()[0], 790)
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())

    def test_broadcast_preview_confirmation_and_selected_audience(self):
        admin = self.login()
        self.join(101, 1, 2)
        self.join(102, 2)
        self.join(103, 1)
        result = self.post(admin, "/admin/broadcasts", action="preview", audience="regions", region="1",
                           message="Training exercise.")
        self.assertEqual(result.status_code, 303)
        self.assertIn(b"2 eligible registered users", admin.get(result.location).data)
        draft = result.location.split("preview=")[1]
        self.assertEqual(self.post(admin, "/admin/broadcasts", action="confirm", id=draft).status_code, 409)
        self.assertFalse(dispatch_regional(self.app))
        self.app.config["REGIONAL_BROADCASTS"] = True
        self.assertEqual(self.post(admin, "/admin/settings", alerts="1", broadcasts="1").status_code, 303)
        self.telegram(103, "leave:1")
        self.join(104, 1)
        self.assertEqual(self.post(admin, "/admin/broadcasts", action="confirm", id=draft).status_code, 303)
        self.assertEqual(self.post(admin, "/admin/broadcasts", action="confirm", id=draft).status_code, 303)
        with patch.object(self.sender, "send", return_value=("accepted", 7, "Accepted", 200, None)) as send:
            self.assertTrue(dispatch_regional(self.app))
            self.assertFalse(dispatch_regional(self.app))
        send.assert_called_once_with(101, "DEMO · WildGuard AI regional broadcast\nTraining exercise.", None, 1)
        result = self.post(admin, "/admin/broadcasts", action="preview", audience="all", message="Lab update.")
        self.assertIn(b"4 eligible registered users", admin.get(result.location).data)

    def station_uploads(self, *, private=False, external=True):
        detector = FakeDetector()
        with database(self.home) as db:
            db.execute("INSERT INTO model VALUES(?, 'Lab model', ?, '', '', '')", (detector.sha, detector.sha))
            db.execute("INSERT INTO model_class VALUES(?,0,'elephant','wildlife62-elephant')", (detector.sha,))
        policy = self.home / "test-policy.json"
        policy.write_text(
            '{"critical":[],"medium":[],"high":["elephant"],"excluded_from_alerts":[],'
            '"min_score":0.6,"external_alerts":' + ("true" if external else "false") + "}", encoding="utf-8"
        )
        with patch("src.backend.registry.register_model", return_value=detector):
            self.app = create_app(self.home, model_manifest="fake", policy_path=policy,
                                  regional_sender=self.sender, regional_test_only=private)
        demo.build_clips(self.home)
        return self.login()

    def submit_clip(self, client, key="upload", **overrides):
        values = dict(state="32", district="1", region="1", masks_reviewed="1", masks="[[[0,0],[0.25,0],[0.25,1],[0,1]]]")
        values.update(overrides)
        data = (self.home / "fixtures/positive.mp4").read_bytes()
        return self.post(client, "/uploads", request_key=key, file=(io.BytesIO(data), "trail.mp4"), **values)

    def process_upload(self):
        with patch("src.station.model.Tracker", FakeTracker):
            self.assertTrue(process_next(self.app))

    def test_uploaded_photo_validates_masks_and_routes_to_enabled_subscribers(self):
        client = self.station_uploads()
        self.join(101, 1)
        self.join(102, 2)
        self.join(103, 1)
        self.telegram(103, "pause")
        self.assertIn(b"Regional Telegram notification", client.get("/").data)
        self.assertEqual(self.submit_clip(client, district="2").status_code, 422)
        self.assertEqual(self.submit_clip(client, masks="invalid").status_code, 422)
        self.assertEqual(self.submit_clip(client, masks_reviewed="").status_code, 422)
        accepted = self.submit_clip(client)
        self.assertEqual(accepted.status_code, 303, accepted.data)
        self.assertEqual(self.submit_clip(client).location, accepted.location)
        self.assertEqual(self.submit_clip(client, region="2").status_code, 409)
        self.process_upload()
        self.assertIn(b"Completed", client.get(accepted.location).data)
        self.assertEqual(self.deliveries(), [(101, "pending")])
        with patch("src.backend.notifications.requests.post") as api:
            api.return_value.status_code = 200
            api.return_value.json.return_value = {"ok": True, "result": {"message_id": 333}}
            self.assertTrue(dispatch_regional(self.app))
            self.assertFalse(dispatch_regional(self.app))
        args, kwargs = api.call_args
        self.assertTrue(args[0].endswith("/sendPhoto"))
        data = kwargs["data"]
        self.assertEqual(data["chat_id"], 101)
        for text in ("DEMO / RECORDED FOOTAGE", "HIGH", "elephant", "92.0%", "Pathanamthitta / Malayalappuzha",
                     "Clip time", "Analyzed", "IST", "Recorded exercise only"):
            self.assertIn(text, data["caption"])
        image = cv2.imdecode(np.frombuffer(kwargs["files"]["photo"][1], np.uint8), cv2.IMREAD_COLOR)
        self.assertLess(image[:, :32].max(), 12)
        with database(self.home) as db:
            incident = db.execute("SELECT incident_id FROM regional_message").fetchone()[0]
            self.assertIn(incident, data["caption"])
            self.assertEqual(db.execute("SELECT count(*) FROM delivery").fetchone()[0], 0)
        self.assertIn(b"Telegram API accepted", client.get("/incidents/" + incident).data)

    def test_default_upload_sends_diagram_without_source_pixels(self):
        client = self.station_uploads()
        self.join(101, 1)
        self.assertEqual(self.submit_clip(client, masks="", masks_reviewed="").status_code, 303)
        self.process_upload()
        with patch.object(self.sender, "send", return_value=("accepted", 17, "Accepted", 200, None)) as send:
            self.assertTrue(dispatch_regional(self.app))
            self.assertFalse(dispatch_regional(self.app))
        _, caption, photo, _ = send.call_args.args
        self.assertIn("DEMO / RECORDED FOOTAGE", caption)
        image = cv2.imdecode(np.frombuffer(photo, np.uint8), cv2.IMREAD_COLOR)
        self.assertLess(int(image[:8, :8].max()), 5)  # JPEG ringing near the diagram title
        self.assertGreater(image.max(), 150)
        self.assertGreater(np.mean(image.max(axis=2) < 12), .85)

        self.assertNotEqual(photo, self.confirmation_photo(client))
        self.assertEqual(self.submit_clip(client, key="public", masks="", private_photo_reviewed="1").status_code, 403)

    def confirmation_photo(self, client):
        with database(self.home) as db:
            row = db.execute("""SELECT e.id, d.* FROM evidence e JOIN incident i ON i.id=e.incident_id
                                JOIN detection d ON d.id=i.detection_id""").fetchone()
        url = "/api/v1/evidence/" + row["id"]
        self.assertNotEqual(self.app.test_client().get(url).status_code, 200)
        with client.get(url) as response:
            self.assertEqual(response.status_code, 200)
            photo = response.data
        path = self.home / "fixtures/positive.mp4"
        for _, pts, frame in media.samples(path):
            if pts == row["last_offset_ms"]:
                annotate_evidence(frame, [row[k] for k in ("x1", "y1", "x2", "y2")], row["raw_label"],
                                  row["score"], row["level"], pts, None)
                self.assertEqual(photo, cv2.imencode(".jpg", frame)[1].tobytes())
                return photo
        self.fail("Confirmation timestamp missing from decoded source")

    def test_private_review_shares_confirmation_photo_only_after_admin_approval(self):
        client = self.station_uploads(private=True)
        self.join(101, 1)
        with database(self.home) as db:
            create_account(db, "operator", "example-password", "operator")
            db.execute("UPDATE subscriber SET test_recipient=1 WHERE chat_id=101")
        options = dict(masks="", masks_reviewed="", private_photo_reviewed="1")
        self.assertEqual(self.submit_clip(self.login("operator"), **options).status_code, 403)
        self.assertEqual(self.submit_clip(client, **options).status_code, 303)
        self.assertEqual(self.submit_clip(client, masks="").status_code, 409)
        self.process_upload()
        expected = self.confirmation_photo(client)
        with patch.object(self.sender, "send", return_value=("accepted", 17, "Accepted", 200, None)) as send:
            self.assertTrue(dispatch_regional(self.app))
        self.assertEqual(send.call_args.args[2], expected)

    def test_private_scope_pins_upload_mode_and_rechecks_test_authorization(self):
        client = self.station_uploads(private=True)
        self.join(101, 1)
        self.join(102, 1)
        self.join(103, 2)
        with database(self.home) as db:
            ids = {row["chat_id"]: row["id"] for row in db.execute("SELECT chat_id,id FROM subscriber")}
        for chat in (101, 103):
            result = self.post(client, "/admin/users", action="test_recipient", id=ids[chat], test_recipient="1")
            self.assertEqual(result.status_code, 303)
            self.assertIn(ids[chat], self.telegram(chat, "settings")["text"])
        self.assertIn(b"Private testing mode", client.get("/admin/settings").data)
        self.assertEqual(self.submit_clip(client).status_code, 303)
        self.process_upload()
        monitor = self.app.extensions["live_monitor"]
        finished = Event()
        monitor.reader = lambda *_: FakeCamera(9, finished)
        monitor.tracker = FakeTracker
        with database(self.home) as db:
            db.execute("UPDATE rule SET level='critical'")
            db.execute("""
                UPDATE camera SET zone_json=(SELECT zone_json FROM run WHERE id='run'),
                                  masks_json='[]'
                WHERE id='cam2'
            """)
        with database(self.home) as db:
            create_account(db, "operator", "example-password", "operator")
        form = dict(camera_id="cam2", private_photo_reviewed="1")
        self.assertEqual(self.post(self.login("operator"), "/live/start", **form).status_code, 403)
        self.app.config["REGIONAL_TEST_ONLY"] = False
        self.assertEqual(self.post(client, "/live/start", **form).status_code, 403)
        self.app.config["REGIONAL_TEST_ONLY"] = True
        self.assertEqual(self.post(client, "/live/start", **form).status_code, 303)
        try:
            self.assertTrue(finished.wait(7), "Synthetic live source did not finish.")
        finally:
            thread = monitor.stop()
            if thread:
                thread.join(timeout=5)
                self.assertFalse(thread.is_alive())
        self.assertEqual(self.deliveries(), [(101, "pending"), (101, "pending")])
        with patch.object(self.sender, "send", return_value=("accepted", 7, "Accepted", 200, None)) as send:
            self.app.config["REGIONAL_TEST_ONLY"] = False
            self.assertFalse(dispatch_regional(self.app))
            self.app.config["REGIONAL_TEST_ONLY"] = True
            self.assertTrue(dispatch_regional(self.app))
            self.assertEqual(send.call_args.args[0], 101)
            self.assertIn("PRIVATE TEST", send.call_args.args[1])
            self.assertIn("CRITICAL", send.call_args.args[1])
            with database(self.home) as db:
                photo = db.execute("SELECT e.object_key FROM evidence e JOIN incident i ON i.id=e.incident_id "
                                   "JOIN detection d ON d.id=i.detection_id WHERE d.run_id=?", (monitor.run_id,)).fetchone()
            self.assertEqual(send.call_args.args[2], (self.home / "evidence" / photo[0]).read_bytes())
            self.assertEqual(self.post(client, "/admin/users", action="test_recipient", id=ids[101]).status_code, 303)
            self.assertFalse(dispatch_regional(self.app))
            self.assertEqual(send.call_count, 1)
        self.assertEqual(self.deliveries(), [(101, "suppressed"), (101, "accepted")])
        self.assertEqual(self.submit_clip(client, key="mode-switch").status_code, 303)
        self.app.config["REGIONAL_TEST_ONLY"] = False
        self.process_upload()
        self.assertEqual(len(self.deliveries()), 2)

    def test_regional_upload_remains_local_when_external_policy_disabled(self):
        client = self.station_uploads(external=False)
        self.join(101, 1)
        self.assertIn(b"policy blocks external alerts", client.get("/admin/settings").data)
        self.assertEqual(self.submit_clip(client).status_code, 303)
        self.process_upload()
        self.assertFalse(dispatch_regional(self.app))
        self.assertFalse(self.deliveries())
        with database(self.home) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM incident").fetchone()[0], 1)

    def test_version_one_migrates_without_changing_legacy_recipient(self):
        legacy = self.home / "legacy"
        legacy.mkdir()
        with database(legacy) as db:
            db.executescript((ROOT / "database/schema.sql").read_text(encoding="utf-8"))
            account = create_account(db, "legacy", "example-password", "admin")
            db.execute("INSERT INTO recipient VALUES('legacy',?,100,100,1,1,1,NULL)", (account,))
        initialize(legacy)
        initialize(legacy)
        with database(legacy) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 4)
            self.assertEqual(tuple(db.execute("SELECT private_chat_id,enabled FROM recipient").fetchone()), (100, 1))
            self.assertEqual(db.execute("SELECT count(*) FROM region").fetchone()[0], 3)
            self.assertEqual(db.execute("SELECT count(*) FROM pragma_foreign_key_check").fetchone()[0], 0)
