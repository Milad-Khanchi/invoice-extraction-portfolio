"""Real PDF, HTTP and PostgreSQL with provider responses replaced at the boundary."""
from contextlib import redirect_stdout
from decimal import Decimal
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from database_case import DatabaseCase
from invoices.api.main import app
from invoices.api import auth
from invoices.persistence.objects import LocalStore
from invoices.persistence.repository import InvoiceRepository, Scope
from invoices.services.sessions import provision
from invoices.provider import ProviderError


class SavedUploadTests(DatabaseCase):
    def setUp(self):
        super().setUp()
        self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(patch.object(auth, "engine", return_value=self.engine))
        self.enterContext(patch.dict("os.environ", INVOICE_MODE="saved", APP_ORIGIN="http://testserver"))
        self.enterContext(patch.dict("os.environ", OPENROUTER_API_KEY="test", VISION="1",
                                     MODEL="google/gemini-3.1-flash-lite"))
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("invoices.persistence.objects.object_store",
                                return_value=LocalStore(self.folder)))
        self.client = self.enterContext(TestClient(app))
        self.client.headers["Origin"] = "http://testserver"
        username, password = str(uuid4()), str(uuid4())
        provision(self.engine, "Workspace", username, password)
        response = self.client.post("/v1/session", json=dict(username=username, password=password))
        self.assertEqual(response.status_code, 200, response.text)
        user = response.json()["user"]
        self.repo = InvoiceRepository(self.engine, Scope(UUID(user["tenant_id"]), UUID(user["user_id"])))
        fixtures = Path("research/tests/fixtures/raw")
        self.pdf = (fixtures / "clean-us-clean-simple.pdf").read_bytes()
        self.fields = dict(
            vendor_name="Acme Industrial Supply Co", invoice_number="ACM-100145",
            invoice_date="2024-03-12", due_date=None, currency="USD",
            subtotal="346.50", tax_amount="25.99", total_amount="372.49",
            line_items=[
                dict(description="Industrial grade bolts, 1/2-inch x 2-inch (pack of 100)",
                     quantity="4", unit_price="48.50", total="194.00"),
                dict(description="Heavy-duty steel washers (pack of 200)",
                     quantity="2", unit_price="32.00", total="64.00"),
                dict(description="Threadlocker adhesive, blue, 10ml",
                     quantity="6", unit_price="14.75", total="88.50"),
            ],
        )
        self.text = self.enterContext(patch("invoices.api.service.complete"))
        self.text.return_value = (json.dumps(dict(self.fields, vendor_name=None)),
                                  {"inference_ms": 11, "prompt_tokens": 45, "cost": 0.0005})
        self.vision = self.enterContext(patch("invoices.api.service.complete_vision"))
        self.vision.return_value = (json.dumps(self.fields), {"completion_tokens": 22, "cost": 0.0007})

    def post(self, suffix=b""):
        return self.client.post("/v1/invoices", headers={"Idempotency-Key": "example"},
                                files={"file": ("private.pdf", self.pdf + suffix)})

    def test_persist_repair_and_replay_without_second_charge(self):
        first = self.post()
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(first.headers["Idempotency-Replayed"], "false")
        second = self.post()
        self.assertEqual(second.headers["Idempotency-Replayed"], "true")
        self.assertEqual(first.json(), second.json())
        self.assertEqual(self.post(b"changed").status_code, 409)
        self.text.assert_called_once()
        self.vision.assert_called_once()
        invoice_id = UUID(first.json()["invoice_id"])
        self.assertIsNone(self.other.get(invoice_id))
        listing = self.client.get("/v1/invoices", params={"status": "ready", "limit": 1})
        self.assertEqual(listing.json()["items"][0]["invoice_id"], str(invoice_id))
        detail = self.client.get(f"/v1/invoices/{invoice_id}")
        self.assertEqual(len(detail.json()["attempts"]), 2)
        self.assertEqual(detail.json()["extraction"], first.json()["extraction"])
        self.assertEqual(detail.json()["original"]["filename"], "private.pdf")
        self.assertIsNone(self.other.original(invoice_id))
        self.assertEqual(len(list(self.folder.glob("*/*"))), 1)
        url = f"/v1/invoices/{invoice_id}/original"
        download = self.client.get(url)
        self.assertEqual(download.content, self.pdf)
        self.assertIn("attachment", download.headers["content-disposition"])
        self.assertEqual(download.headers["cache-control"], "no-store")
        image = self.client.get(url + "?preview=true")
        self.assertTrue(image.content.startswith(b"\x89PNG"))
        self.assertEqual(image.headers["x-page-count"], "1")
        self.assertEqual(self.client.get(url + "?preview=true&page=2").status_code, 422)
        self.text.assert_called_once()
        self.vision.assert_called_once()
        original, repaired = self.repo.attempts(invoice_id)
        self.assertEqual(original.input_tokens, 45)
        self.assertEqual(original.duration_ms, 11)
        self.assertEqual(repaired.output_tokens, 22)
        self.assertEqual(original.cost + repaired.cost, Decimal("0.0012"))
        self.assertLess(original.scores_json["overall"], repaired.scores_json["overall"])
        self.assertEqual(repaired.scores_json, first.json()["extraction"]["scores"])
        self.assertEqual(first.json()["status"], "ready")

    def test_vision_timeout_preserves_first_snapshot(self):
        self.vision.side_effect = ProviderError("timeout")
        response = self.post()
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["status"], "needs_review")
        original, failed = self.repo.attempts(UUID(response.json()["invoice_id"]))
        self.assertEqual(original.scores_json, response.json()["extraction"]["scores"])
        self.assertIsNone(failed.scores_json)
        self.assertEqual(failed.reason_codes, ["timeout"])
        self.assertIsNone(failed.cost)

    def test_text_failure_releases_claim_for_retry(self):
        self.text.side_effect = ProviderError("timeout")
        self.assertEqual(self.post().status_code, 502)
        self.assertEqual(self.repo.summaries(), [])
        self.assertEqual(list(self.folder.glob("*/*")), [])
        self.text.side_effect = None
        self.text.return_value = json.dumps(self.fields), {}
        response = self.post()
        self.assertEqual(response.status_code, 201, response.text)
        self.vision.assert_not_called()
        self.assertEqual(len(self.repo.attempts(UUID(response.json()["invoice_id"]))), 1)

    def test_original_is_private_and_integrity_checked(self):
        invoice_id = self.post().json()["invoice_id"]
        url = f"/v1/invoices/{invoice_id}/original"
        path = next(self.folder.glob("*/*"))
        path.write_bytes(b"x" * len(self.pdf))
        self.assertEqual(self.client.get(url).status_code, 503)
        self.assertEqual(self.client.get(f"/v1/invoices/{invoice_id}").status_code, 200)
        username, password = str(uuid4()), str(uuid4())
        provision(self.engine, "Other", username, password)
        self.client.post("/v1/session", json=dict(username=username, password=password))
        self.client.headers["X-Tenant-ID"] = str(self.repo.scope.tenant_id)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(url + "?preview=true").status_code, 404)
        self.client.cookies.clear()
        self.assertEqual(self.client.get(url).status_code, 401)

    def test_search_and_date_range(self):
        invoice_id = self.post().json()["invoice_id"]
        for term in (self.fields["vendor_name"].lower(), self.fields["invoice_number"]):
            result = self.client.get("/v1/invoices", params={"q": term})
            self.assertEqual(result.json()["items"][0]["invoice_id"], invoice_id)
        for query in ("q=%25", "to_date=2000-01-01", "from_date=2100-01-01"):
            self.assertEqual(self.client.get("/v1/invoices?" + query).json()["items"], [])
