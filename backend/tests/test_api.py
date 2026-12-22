from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from invoices.api.main import MAX_ACTIVE, MAX_BODY, app
from invoices.ingestion import Page
from invoices.provider import ProviderError
from test_pipeline import ANSWER, DATA, TEXT


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.client = self.enterContext(TestClient(app))
        self.logs = self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(patch.dict("os.environ", OPENROUTER_API_KEY="private-key",
                                     MODEL="google/gemini-3.1-flash-lite", VISION="0"))
        self.complete = self.enterContext(patch("invoices.api.service.complete",
                                                return_value=(ANSWER, {"cost": 0.003})))
        self.reader = self.enterContext(patch("invoices.pipeline.ingest", return_value=[Page(TEXT, "pdf_text")]))

    def upload(self, data=b"%PDF-test"):
        return self.client.post("/v1/extractions", files={"file": ("secret-name.pdf", data)})

    def test_upload_returns_contract_and_cleans_temp(self):
        response = self.upload()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["invoice_number"], DATA["invoice_number"])
        self.assertFalse(response.json()["needs_review"])
        self.assertFalse(Path(self.reader.call_args.args[0]).exists())
        events = [json.loads(line) for line in self.logs.getvalue().splitlines()]
        self.assertEqual({e["request_id"] for e in events}, {response.headers["x-request-id"]})
        self.assertEqual(next(e["cost"] for e in events if "cost" in e), 0.003)
        for secret in ["secret-name", "private-key", "Blue Bird", "AA-0004"]:
            self.assertNotIn(secret, self.logs.getvalue())

    def test_rejected_uploads_do_not_spend(self):
        self.assertEqual(self.upload(b"text").status_code, 415)
        self.assertEqual(self.client.post("/v1/extractions").status_code, 400)
        response = self.client.post("/v1/extractions", headers={"Content-Length": str(MAX_BODY + 1)})
        self.assertEqual(response.status_code, 413)
        with patch.object(app.state, "active", MAX_ACTIVE):
            self.assertEqual(self.upload().status_code, 503)
        self.complete.assert_not_called()

    def test_provider_error_is_safe_and_traceable(self):
        self.complete.side_effect = ProviderError("http_429")
        response = self.upload()
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["request_id"], response.headers["x-request-id"])
        self.assertNotIn("private-key", response.text + self.logs.getvalue())
        self.assertEqual(app.state.active, 0)

    def test_review_is_successful_and_vision_off_by_default(self):
        self.complete.return_value = json.dumps(dict(DATA, vendor_name=None)), {}
        with patch("invoices.api.service.complete_vision") as vision:
            response = self.upload()
            self.assertTrue(response.json()["needs_review"])
            vision.assert_not_called()

    def test_health_and_schema_work_without_calls(self):
        with patch.dict("os.environ", OPENROUTER_API_KEY=""):
            self.assertEqual(self.client.get("/health/live").status_code, 200)
            self.assertEqual(self.client.get("/health/ready").status_code, 503)
            self.assertEqual(self.upload().status_code, 503)
        schema = self.client.get("/openapi.json").json()
        self.assertIn("multipart/form-data", schema["paths"]["/v1/extractions"]["post"]["requestBody"]["content"])
        self.complete.assert_not_called()

    def test_cross_site_or_multiple_files_are_refused(self):
        files = [("file", ("a.pdf", b"%PDF-test"))]
        self.assertEqual(self.client.post("/v1/extractions", files=files * 2).status_code, 400)
        response = self.client.post("/v1/extractions", files=files, headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(response.status_code, 403)
        self.complete.assert_not_called()

    def test_opt_in_vision_preserves_routing_metadata(self):
        self.complete.return_value = json.dumps(dict(DATA, vendor_name=None)), {}
        with patch.dict("os.environ", VISION="1"), patch("invoices.pipeline.render", return_value=[b"jpg"]), \
                patch("invoices.api.service.complete_vision", return_value=(ANSWER, {})) as vision:
            response = self.upload()
        vision.assert_called_once()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["routing"]["target_fields"], ["vendor_name"])
        self.assertFalse(response.json()["needs_review"])

    def test_saved_upload_requires_trusted_identity_before_processing(self):
        response = self.client.post("/v1/invoices", files={"file": ("secret.pdf", b"%PDF-test")},
                                    headers={"Idempotency-Key": "key", "X-Tenant-ID": "forged"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "authentication_required")
        self.reader.assert_not_called()
        self.complete.assert_not_called()
