from contextlib import redirect_stdout
from io import StringIO
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from invoices.api import auth
from invoices.api.main import app
from invoices.services.sessions import Identity, provision


class AuthTests(TestCase):
    def setUp(self):
        self.logs = self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(patch.dict("os.environ", INVOICE_MODE="saved", APP_ORIGIN="https://desk.test"))
        self.client = self.enterContext(TestClient(app, base_url="https://desk.test"))
        self.client.headers["Origin"] = "https://desk.test"
        self.engine = self.enterContext(patch.object(auth, "engine"))
        self.login = self.enterContext(patch.object(auth.sessions, "login"))
        self.credentials = {"username": "demo", "password": "private-value"}

    def test_local_mode_does_not_need_storage(self):
        with patch.dict("os.environ", INVOICE_MODE="local"):
            self.assertEqual(self.client.get("/v1/session").json(), {"mode": "local", "user": None})
            self.assertEqual(self.client.post("/v1/session", json=self.credentials).status_code, 403)
        self.engine.assert_not_called()

    def test_saved_mode_closes_anonymous_extraction(self):
        self.assertEqual(self.client.post("/v1/extractions").status_code, 403)
        for path in ["/v1/session", "/v1/invoices", f"/v1/invoices/{uuid4()}"]:
            self.assertEqual(self.client.get(path).status_code, 401)
        self.engine.assert_not_called()

    def test_login_origin_required_before_database(self):
        del self.client.headers["Origin"]
        self.assertEqual(self.client.post("/v1/session", json=self.credentials).status_code, 403)
        self.client.headers["Origin"] = "https://desk.test.invalid"
        self.assertEqual(self.client.post("/v1/session", json=self.credentials).status_code, 403)
        self.engine.assert_not_called()

    def test_validation_never_echoes_credentials(self):
        response = self.client.post("/v1/session", json={**self.credentials, "tenant_id": "client"})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("private-value", self.logs.getvalue() + response.text)
        self.login.assert_not_called()

    def test_https_cookie_is_protected_and_response_is_not_cached(self):
        self.login.return_value = Identity(uuid4(), "demo", uuid4(), "Demo"), "opaque-token"
        response = self.client.post("/v1/session", json=self.credentials)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Secure", response.headers["set-cookie"])
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertNotIn("opaque-token", response.text + self.logs.getvalue())

    def test_demo_password_length_boundaries(self):
        with patch("invoices.services.sessions.Session") as session:
            for size in (5, 257):
                with self.subTest(size=size), self.assertRaisesRegex(ValueError, "6–256"):
                    provision(self.engine, "Demo", "demo", "a" * size)
            session.assert_not_called()
            for size in (6, 256):
                with self.subTest(size=size):
                    provision(self.engine, "Demo", "demo", "a" * size)
            self.assertEqual(session.call_count, 2)
