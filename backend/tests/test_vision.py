import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from PIL import Image

from invoices.ingestion import Page
from invoices.openrouter import MODELS, complete_vision
from invoices.pipeline import extract
from invoices.provider import ProviderError
from invoices.vision import MAX_PAGES, render
from test_pipeline import ANSWER, DATA, TEXT


class FallbackTests(TestCase):
    def setUp(self):
        self.pages = [Page(TEXT, "pdf_text")]
        self.reader = self.enterContext(patch("invoices.pipeline.ingest", return_value=self.pages))
        self.render = self.enterContext(patch("invoices.pipeline.render", return_value=[b"image"]))
        self.vision = Mock(return_value=ANSWER)
        self.initial = dict(DATA, vendor_name=None)

    def run_case(self):
        return extract(Path("invoice"), lambda _: json.dumps(self.initial), vision=self.vision)

    def test_text_only_default_never_renders(self):
        result = extract(Path("invoice"), lambda _: json.dumps(self.initial))
        self.assertTrue(result["needs_review"])
        self.render.assert_not_called()

    def test_accept_and_printed_conflict_skip_vision(self):
        self.initial = DATA.copy()
        self.assertFalse(self.run_case()["needs_review"])
        self.initial["total_amount"] = "22.00"
        self.pages[0] = Page(TEXT.replace("21.", "22."), "pdf_text")
        self.assertIn("total_mismatch", self.run_case()["routing"]["conflicts"])
        self.render.assert_not_called()
        self.vision.assert_not_called()

    def test_supported_repair_accepts_and_ignores_unrelated_changes(self):
        self.vision.return_value = json.dumps(dict(DATA, invoice_number="other", total_amount="1"))
        result = self.run_case()
        self.vision.assert_called_once_with([b"image"])
        self.assertEqual(result["routing"]["target_fields"], ["vendor_name"])
        self.assertTrue(result["routing"]["fallback_used"])
        self.assertFalse(result["needs_review"])
        self.assertEqual(result["invoice_number"], DATA["invoice_number"])
        self.assertEqual(result["total_amount"], "21.00")
        self.assertGreater(result["scores"]["overall"], result["routing"]["initial_score"])

    def test_full_route_rechecks_against_local_evidence_once(self):
        self.initial.update(line_items=[], subtotal=None, tax_amount=None, total_amount=None)
        self.vision.return_value = json.dumps(dict(DATA, vendor_name="Unseen Company"))
        result = self.run_case()
        self.assertEqual(result["routing"]["initial_decision"], "full_vision")
        self.assertEqual(result["routing"]["decision"], "human_review")
        self.assertNotIn("vendor_name", result["evidence"])
        self.vision.assert_called_once()

    def test_render_failure_retains_text_without_call(self):
        self.render.side_effect = OSError("private")
        result = self.run_case()
        self.assertEqual(result["routing"]["fallback_status"], "render_failed")
        self.assertFalse(result["routing"]["fallback_used"])
        self.vision.assert_not_called()

    def test_page_limit_skips_render(self):
        self.pages.extend([Page("continued", "pdf_text")] * MAX_PAGES)
        self.assertEqual(self.run_case()["routing"]["fallback_status"], "page_limit")
        self.render.assert_not_called()

    def test_provider_failure_or_malformed_json_preserves_review(self):
        self.vision.side_effect = [ProviderError("http_429"), "bad json"]
        for status in ("http_429", "invalid_or_unsafe_patch"):
            result = self.run_case()
            self.assertEqual(result["routing"]["fallback_status"], status)
            self.assertEqual(result["routing"]["decision"], "human_review")
            self.assertIsNone(result["vendor_name"])
            self.assertNotIn("bad json", json.dumps(result))
        self.assertEqual(self.vision.call_count, 2)

    def test_patch_cannot_drop_verified_line(self):
        self.initial["line_items"] = DATA["line_items"] + [dict(DATA["line_items"][0], description=None)]
        self.vision.return_value = json.dumps(dict(DATA, line_items=[
            dict(DATA["line_items"][0], description="Other")]))
        result = self.run_case()
        self.assertEqual(result["routing"]["fallback_status"], "invalid_or_unsafe_patch")
        self.assertEqual(len(result["line_items"]), 2)

    def test_lower_score_keeps_original_table(self):
        self.initial["line_items"] = [dict(DATA["line_items"][0], quantity=None)]
        self.vision.return_value = json.dumps(dict(self.initial, line_items=[
            dict(description="Missing", quantity=None, unit_price=None, total=None)]))
        result = self.run_case()
        self.assertEqual(result["routing"]["fallback_status"], "score_regression")
        self.assertEqual(result["line_items"][0]["description"], "Wire")

    def test_low_ocr_alone_does_not_trigger_empty_patch(self):
        self.initial = DATA
        self.pages[0] = Page(TEXT, "image_ocr", (10,))
        self.assertEqual(self.run_case()["routing"]["fallback_status"], "no_repairable_fields")
        self.vision.assert_not_called()


class ImageRequestTests(TestCase):
    def test_render_jpeg_and_enforce_budget(self):
        with TemporaryDirectory() as folder:
            source = Path(folder) / "source.png"
            Image.new("RGBA", (30, 20)).save(source)
            self.assertTrue(render(source, 1)[0].startswith(b"\xff\xd8"))
            with patch("invoices.vision.MAX_JPEG_BYTES", 1), self.assertRaises(ValueError):
                render(source, 1)

    def test_one_ordered_request_records_usage(self):
        response = {"choices": [{"message": {"content": ANSWER}, "finish_reason": "stop"}],
                    "usage": {"cost": 0.002}}
        with patch("invoices.openrouter.request", return_value=response) as send:
            _, usage = complete_vision([b"a", b"b"], MODELS[0], "fake")
        send.assert_called_once()
        content = send.call_args.args[0]["messages"][1]["content"]
        self.assertEqual([p["image_url"]["url"].split(",")[1] for p in content], ["YQ==", "Yg=="])
        self.assertEqual(usage["cost"], 0.002)
