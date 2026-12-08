"""HTTP and disclosure regressions for dashboard form feedback."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.backend.app import create_app
from src.backend.feedback import public_job_failure
from src.backend.store import create_account, database


class FormFeedbackTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.app = create_app(self.home)
        with database(self.home) as db:
            create_account(db, "admin", "disposable-password", "admin")
        self.client = self.app.test_client()
        self.client.get("/login")
        with self.client.session_transaction() as session:
            csrf = session["csrf"]
        self.client.post("/login", data=dict(csrf=csrf, username="admin", password="disposable-password"))
        with self.client.session_transaction() as session:
            self.csrf = session["csrf"]

    def test_html_and_enhanced_forms_return_the_same_conflict(self):
        data = dict(csrf=self.csrf, name="Malayalappuzha", state="32", district="1")
        response = self.client.post("/admin/regions", data=data)
        self.assertEqual(response.status_code, 409)
        self.assertIn(b"Region Management", response.data)
        self.assertIn(b"A region with this name already exists", response.data)
        self.assertIn(b'value="32" selected', response.data)
        response = self.client.post("/admin/regions", data=data, headers={"Accept": "application/json"})
        self.assertEqual(response.status_code, 409)
        self.assertIn("already exists", response.json["error"]["message"])

    def test_auth_csrf_and_method_errors_keep_their_status(self):
        headers = {"Accept": "application/json"}
        response = self.app.test_client().post("/admin/settings", headers=headers)
        self.assertEqual((response.status_code, response.json["error"]["code"]), (401, "AUTH_REQUIRED"))
        response = self.client.post("/admin/settings", headers=headers)
        self.assertEqual((response.status_code, response.json["error"]["code"]), (403, "CSRF"))
        response = self.client.post("/dashboard", headers=headers, data={"csrf": self.csrf})
        self.assertEqual(response.status_code, 405)
        self.assertIn("GET", response.headers["Allow"])

    def test_unexpected_failure_stays_private_and_rolls_back(self):
        with patch("src.backend.regional_admin.save_scope", side_effect=RuntimeError("private fixture detail")):
            with self.assertLogs(self.app.logger, "ERROR"):
                response = self.client.post("/admin/regions", headers={"Accept": "application/json"},
                                            data={"csrf": self.csrf})
        self.assertEqual(response.status_code, 500)
        self.assertNotIn(b"private fixture detail", response.data)
        self.assertNotIn(b"Traceback", response.data)
        self.assertTrue(response.json["error"]["request_id"])
        self.assertNotIn("private fixture detail", public_job_failure("private fixture detail"))
        with database(self.home) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM region").fetchone()[0], 3)
