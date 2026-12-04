import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from app import create_app
from integrations import INSUFFICIENT


class SignalRoomTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.path = Path(workspace.name) / "sample.sqlite3"
        self.settings = {
            "TESTING": True, "SECRET_KEY": "test-key", "ADMIN_PASSCODE": "test-password",
            "SESSION_COOKIE_SECURE": False, "DATABASE_PATH": self.path,
            "GEMINI_API_KEY": "", "GEMINI_MODEL": "gemini-3.1-flash-lite",
            "RESEND_API_KEY": "", "MAIL_FROM": "", "MAIL_TO": "",
        }
        self.app = create_app(self.settings)
        self.client = self.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as session:
            self.csrf = session["csrf"]

    def post_lead(self, **fields):
        data = {
            "name": "Demo Learner", "email": "learner@example.com", "phone": "",
            "interest": "General enquiry", "message": "Is there a weekend cohort?",
            "csrf": self.csrf,
        }
        return self.client.post("/enquiry", data=data | fields)

    def chat(self, question):
        return self.client.post("/chat", json={"question": question}, headers={"X-CSRF-Token": self.csrf})

    def stored_activity(self):
        with sqlite3.connect(self.path) as connection:
            return connection.execute("SELECT kind, detail FROM activity ORDER BY id").fetchall()

    def test_invalid_lead_does_not_save(self):
        response = self.post_lead(name="", email="bad", phone="abc", interest="invalid", message="hi")
        self.assertEqual(response.status_code, 422)
        for field in ("name", "email", "phone", "interest", "message"):
            self.assertIn(f'id="{field}-error"'.encode(), response.data)
        with sqlite3.connect(self.path) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM leads").fetchone()[0], 0)
        self.assertEqual(self.stored_activity(), [])

    def test_csrf(self):
        self.assertEqual(self.post_lead(csrf="wrong").status_code, 400)

    def test_save_receipt_activity_and_restart(self):
        response = self.post_lead()
        self.assertEqual(response.status_code, 303)
        receipt = self.client.get(response.location)
        self.assertIn(b"Sample enquiry #1 saved. Email unconfigured.", receipt.data)
        self.assertEqual([item[0] for item in self.stored_activity()], ["Lead saved", "Email unconfigured"])

        client = create_app(self.settings).test_client()
        self.assertEqual(client.get("/admin").status_code, 302)
        self.assertEqual(client.get("/admin/leads.csv").status_code, 302)
        client.get("/admin/login")
        with client.session_transaction() as session:
            data = {"csrf": session["csrf"], "passcode": "wrong"}
        self.assertEqual(client.post("/admin/login", data=data).status_code, 401)
        data["passcode"] = self.settings["ADMIN_PASSCODE"]
        self.assertEqual(client.post("/admin/login", data=data).status_code, 303)
        dashboard = client.get("/admin?q=learner")
        self.assertIn(b"learner@example.com", dashboard.data)
        self.assertIn(b"Email unconfigured", dashboard.data)
        self.assertIn(b"No matching enquiries", client.get("/admin?q=absent").data)
        self.assertIn(b"learner@example.com", client.get("/admin/leads.csv?q=learner").data)
        with client.session_transaction() as session:
            csrf = session["csrf"]
        self.assertEqual(client.post("/admin/logout", data={"csrf": csrf}).status_code, 303)
        self.assertEqual(client.get("/admin").status_code, 302)

    @patch("integrations.requests.post")
    def test_resend_outcomes_preserve_leads(self, post):
        self.app.config.update(RESEND_API_KEY="test", MAIL_FROM="from@example.com", MAIL_TO="to@example.com")
        post.side_effect = [
            Mock(ok=True, json=Mock(return_value={"id": "test-message-id"})),
            Mock(ok=False, status_code=403),
            requests.Timeout(),
        ]
        for _ in range(3):
            self.assertEqual(self.post_lead().status_code, 303)
        events = self.stored_activity()
        self.assertEqual([event[0] for event in events], [
            "Lead saved", "Email accepted", "Lead saved", "Email rejected",
            "Lead saved", "Email outcome unknown",
        ])
        self.assertIn("test-message-id", events[1][1])
        self.assertIn("403", events[3][1])

    def test_chat_unconfigured(self):
        self.assertEqual(self.chat("What are the fees?").status_code, 503)
        self.assertEqual(self.chat(" ").status_code, 400)
        self.assertFalse(self.client.get("/chat/status").json["active"])

    @patch("app.ask_gemini")
    def test_chat_status_checks_provider_and_caches_result(self, ask):
        self.app.config["GEMINI_API_KEY"] = "test"
        ask.return_value = ("Unavailable", 503)
        self.assertFalse(self.client.get("/chat/status").json["active"])
        ask.return_value = ("Sample tuition is ₹7,500.", 200)
        self.assertFalse(self.client.get("/chat/status").json["active"])
        with patch("app.monotonic", return_value=float("inf")):
            self.assertEqual(self.client.get("/chat/status").json, {
                "active": True, "message": "Gemini is active",
            })
        self.assertTrue(self.client.get("/chat/status").json["active"])
        self.assertEqual(ask.call_count, 2)

    @patch("integrations.time.sleep")
    @patch("integrations.requests.post", side_effect=requests.ReadTimeout)
    def test_chat_timeout(self, post, sleep):
        self.app.config["GEMINI_API_KEY"] = "test"
        response = self.chat("What are the fees?")
        self.assertEqual(response.status_code, 504)
        self.assertIn("took too long", response.json["answer"])
        self.assertEqual(post.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    @patch("integrations.time.sleep")
    @patch("integrations.requests.post")
    def test_grounded_chat_and_retry(self, post, sleep):
        self.app.config["GEMINI_API_KEY"] = "test"
        post.side_effect = [
            Mock(status_code=429), Mock(status_code=503),
            Mock(status_code=200, json=Mock(return_value={
                "candidates": [{"content": {"parts": [{"text": "Sample tuition is ₹7,500."}]}}],
            })),
        ]
        result = self.chat("What are the fees?")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["sources"], ["Fees and payment"])
        self.assertEqual(post.call_count, 3)
        self.assertEqual(sleep.call_count, 2)
        self.assertIn("₹7,500", str(post.call_args.kwargs["json"]))
        self.assertEqual(self.chat("Weather in Reykjavik?").json["answer"], INSUFFICIENT)
        self.assertEqual(post.call_count, 3)

    @patch("integrations.time.sleep")
    @patch("integrations.requests.post")
    def test_chat_retry_exhaustion(self, post, sleep):
        self.app.config["GEMINI_API_KEY"] = "test"
        for code in (429, 503):
            with self.subTest(code=code):
                post.reset_mock()
                sleep.reset_mock()
                post.return_value = Mock(status_code=code)
                response = self.chat("What are the fees?")
                self.assertEqual(response.status_code, code)
                self.assertEqual(response.json["sources"], [])
                self.assertEqual(post.call_count, 3)
                self.assertEqual(sleep.call_count, 2)


if __name__ == "__main__":
    unittest.main()
