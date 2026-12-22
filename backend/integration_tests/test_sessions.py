"""Exercise the real login boundary against a disposable PostgreSQL cluster."""
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from database_case import DatabaseCase
from invoices.api import auth
from invoices.api.main import app
from invoices.persistence.models import LoginSession, User
from invoices.persistence.repository import Scope, Snapshot
from invoices.services.sessions import digest, provision


class SessionTests(DatabaseCase):
    def setUp(self):
        self.logs = self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(patch.object(auth, "engine", return_value=self.engine))
        self.enterContext(patch.dict("os.environ", INVOICE_MODE="saved", APP_ORIGIN="http://testserver"))
        self.client = self.enterContext(TestClient(app))
        self.client.headers["Origin"] = "http://testserver"
        self.credentials = dict(username=str(uuid4()), password=str(uuid4()))
        provision(self.engine, "Demo", **self.credentials)

    def login(self):
        response = self.client.post("/v1/session", json=self.credentials)
        self.assertEqual(response.status_code, 200, response.text)
        return response

    def test_hashes_rotation_and_logout(self):
        response = self.login()
        cookie = response.headers["set-cookie"].lower()
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=strict", cookie)
        old = self.client.cookies[auth.COOKIE]
        with self.engine.connect() as db:
            encoded = db.scalar(select(User.password_hash).where(User.username == self.credentials["username"]))
            self.assertTrue(encoded.startswith("$argon2id$"))
            self.assertEqual(db.scalar(select(LoginSession.token_digest).where(
                LoginSession.user_id == UUID(response.json()["user"]["user_id"]))), digest(old))
        self.login()
        self.assertNotEqual(old, self.client.cookies[auth.COOKIE])
        self.assertEqual(self.client.get("/v1/session").status_code, 200)
        self.assertEqual(self.client.delete("/v1/session").status_code, 204)
        self.assertEqual(self.client.get("/v1/invoices").status_code, 401)
        self.client.cookies.set(auth.COOKIE, old)
        self.assertEqual(self.client.get("/v1/session").status_code, 401)
        for value in (*self.credentials.values(), old, encoded):
            self.assertNotIn(value, self.logs.getvalue())

    def test_expired_session_denied(self):
        self.login()
        token = self.client.cookies[auth.COOKIE]
        with self.engine.begin() as db:
            db.execute(update(LoginSession).where(LoginSession.token_digest == digest(token))
                       .values(expires_at=func.now()))
        self.assertEqual(self.client.get("/v1/invoices").status_code, 401)
        self.assertEqual(self.client.post("/v1/invoices").status_code, 401)

    def test_tenant_identity_cannot_be_overridden(self):
        user = self.login().json()["user"]
        scope = Scope(UUID(user["tenant_id"]), UUID(user["user_id"]))
        other = self.member()
        scores = {"overall": 100, "policy": "test"}
        invoice_id = other.complete(other.claim("a", b"test"), {"scores": scores, "needs_review": False},
                                    [Snapshot("text", "accept", "demo", "test", 20, scores)])
        self.assertNotEqual(scope.tenant_id, other.scope.tenant_id)
        self.client.headers["X-Tenant-ID"] = str(other.scope.tenant_id)
        self.assertEqual(self.client.get("/v1/invoices").json()["items"], [])
        self.assertEqual(self.client.get(f"/v1/invoices/{invoice_id}").status_code, 404)
        self.assertEqual(self.client.post("/v1/invoices").status_code, 400)
        self.client.headers["Origin"] = "https://untrusted.invalid"
        self.assertEqual(self.client.post("/v1/invoices").status_code, 403)
        self.assertEqual(self.client.delete("/v1/session").status_code, 403)

    def test_bad_credentials_and_unknown_user_have_same_response(self):
        for change in [{"password": "wrong"}, {"username": "unknown"}]:
            response = self.client.post("/v1/session", json={**self.credentials, **change})
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json()["code"], "invalid_credentials")
            self.assertNotIn(auth.COOKIE, self.client.cookies)
