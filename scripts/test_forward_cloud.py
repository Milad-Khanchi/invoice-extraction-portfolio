import unittest

import httpx2
from fastapi.testclient import TestClient

from forward_cloud import HOST, ORIGIN, preview

WEB = "https://invoice-frontend-example.a.run.app"
API = "https://invoice-backend-example.a.run.app"


class ForwardTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.anonymous = 403

    def respond(self, request):
        if "authorization" not in request.headers:
            return httpx2.Response(self.anonymous)
        self.assertEqual(request.headers["authorization"], "Bearer local-test")
        if request.url.path == "/v1/session" and request.method == "POST":
            return httpx2.Response(200, headers={"set-cookie": "invoice_session=" + "a"*43 + "; Path=/v1; Secure"})
        if request.url.path == "/v1/session" and request.method == "DELETE":
            return httpx2.Response(204)
        if request.url.path == "/v1/invoices" or request.url.path.endswith("/original"):
            self.calls.append(request)
            return httpx2.Response(200, headers={"X-Page-Count": "2"})
        self.assertNotIn("cookie", request.headers)
        self.assertNotIn("x-serverless-authorization", request.headers)
        self.calls.append(request)
        if request.url.path == "/":
            return httpx2.Response(200, text='<div id="root"></div>')
        return httpx2.Response(200, json={"status": "ready"})

    def client(self):
        app = preview(WEB, API, "local-test", httpx2.MockTransport(self.respond))
        return self.enterContext(TestClient(app, base_url=ORIGIN))

    def test_public_service_rejected(self):
        self.anonymous = 200
        with self.assertRaisesRegex(RuntimeError, "anonymous denial"):
            self.client()
        self.assertFalse(self.calls)

    def test_static_and_api_routes_replace_browser_identity(self):
        client = self.client()
        for path, target in [("/", WEB), ("/assets/index-BkjjofyB.js", WEB),
                             ("/assets/index-D24hr5fq.css", WEB), ("/v1/session", API)]:
            response = client.get(path, headers={"Authorization": "other", "Cookie": "private",
                                                  "X-Serverless-Authorization": "other"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(str(self.calls[-1].url), target + path)
            self.assertNotIn("authorization", response.headers)

    def test_reject_foreign_or_unexpected_requests(self):
        client = self.client()
        self.calls.clear()
        for headers in [{"host": "foreign.invalid"}, {"origin": "https://example.org"},
                        {"sec-fetch-site": "cross-site"}]:
            self.assertEqual(client.get("/", headers=headers).status_code, 403)
        self.assertEqual(client.post("/v1/extractions").status_code, 403)
        self.assertEqual(client.get("/v1/accounts").status_code, 404)
        self.assertFalse(self.calls)

    def test_upload_sent_once_with_boundary(self):
        client = self.client()
        self.calls.clear()
        response = client.post("/v1/extractions", headers={"Origin": ORIGIN, "Host": HOST},
                               files={"file": ("sample.pdf", b"fake-pdf")})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.calls), 1)
        request = self.calls[0]
        self.assertEqual(str(request.url), API + "/v1/extractions")
        self.assertIn("boundary=", request.headers["content-type"])
        self.assertIn(b"fake-pdf", request.content)

    def test_saved_session_isolated_and_history_forwarded(self):
        client = self.client()
        login = client.post("/v1/session", headers={"Origin": ORIGIN}, json={"username": "test"})
        self.assertIn("HttpOnly", login.headers["set-cookie"])
        client.get("/v1/invoices?q=example")
        self.assertEqual(self.calls[-1].headers["cookie"], "invoice_session=" + "a"*43)
        self.assertEqual(self.calls[-1].url.params["q"], "example")
        client.post("/v1/invoices", headers={"Origin": ORIGIN, "Idempotency-Key": "test-key"},
                    files={"file": ("test.pdf", b"fake")})
        self.assertEqual(self.calls[-1].headers["idempotency-key"], "test-key")
        preview_url = "/v1/invoices/" + "a"*36 + "/original?preview=true&page=2"
        self.assertEqual(client.get(preview_url).headers["x-page-count"], "2")
        self.assertEqual(self.calls[-1].url.params["page"], "2")
        self.assertEqual(client.delete("/v1/session", headers={"Origin": ORIGIN}).status_code, 204)
        client.get("/v1/invoices")
        self.assertNotIn("cookie", self.calls[-1].headers)
