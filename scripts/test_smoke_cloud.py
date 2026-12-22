import contextlib
import io
import unittest
from unittest.mock import patch

import httpx2

from smoke_cloud import check


class CloudSmokeTests(unittest.TestCase):
    def setUp(self):
        self.anonymous = 403
        self.ready = 200
        self.posts = 0
        self.protected = []
        self.unprotected = None
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.token = self.enterContext(patch("smoke_cloud.gcloud", return_value="synthetic-token"))
        self.client = self.enterContext(httpx2.Client(
            base_url="https://example.invalid", transport=httpx2.MockTransport(self.respond)
        ))

    def respond(self, request):
        if "Authorization" not in request.headers:
            return httpx2.Response(self.anonymous)
        self.assertEqual(request.headers["Authorization"], "Bearer synthetic-token")
        if request.method == "POST":
            self.posts += 1
            self.fail("Health checks must not submit uploads")
        if request.url.path in ("/v1/session", "/v1/invoices"):
            self.protected.append(request.url.path)
            if request.url.path == self.unprotected:
                return httpx2.Response(200, json={"mode": "local"})
            return httpx2.Response(401, json={"code": "authentication_required"})
        if request.url.path == "/health/live":
            return httpx2.Response(200, json={"status": "alive"})
        return httpx2.Response(self.ready, json={"status": "ready"})

    def test_saved_requires_login_without_upload(self):
        check(self.client, saved=True)
        self.assertEqual(self.protected, ["/v1/session", "/v1/invoices"])
        self.assertEqual(self.posts, 0)

    def test_saved_rejects_local_mode(self):
        self.unprotected = "/v1/session"
        with self.assertRaises(SystemExit):
            check(self.client, saved=True)

    def test_saved_rejects_unprotected_history(self):
        self.unprotected = "/v1/invoices"
        with self.assertRaises(SystemExit):
            check(self.client, saved=True)

    def test_default_no_upload(self):
        check(self.client)
        self.assertEqual(self.posts, 0)
        self.assertNotIn("synthetic-token", self.output.getvalue())

    def test_public_service_stops_before_authentication(self):
        self.anonymous = 200
        with self.assertRaises(SystemExit):
            check(self.client)
        self.token.assert_not_called()
        self.assertEqual(self.posts, 0)

    def test_unready_service_stops_before_upload(self):
        self.ready = 503
        with self.assertRaises(SystemExit):
            check(self.client)
        self.assertEqual(self.posts, 0)
