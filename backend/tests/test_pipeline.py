from contextlib import redirect_stderr
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from invoices.cli import main, write_result
from invoices.ingestion import Page, pdf_pages
from invoices.openrouter import MODELS, complete
from invoices.pipeline import extract
from invoices.provider import ProviderError

TEXT = """Blue Bird Supply
Invoice #: AA-0004
Issued: 2026-03-01
Description Quantity Unit price Amount
Wire 2 10.00 20.00
Subtotal 20.00
Tax 1.00
Total USD 21.00"""
DATA = dict(vendor_name="Blue Bird Supply", invoice_number="AA-0004",
            invoice_date="2026-03-01", due_date=None, currency="USD", subtotal="20.00",
            tax_amount="1.00", total_amount="21.00",
            line_items=[dict(description="Wire", quantity="2", unit_price="10", total="20")])
ANSWER = json.dumps(DATA)


class PipelineTests(TestCase):
    def test_mixed_document_retains_page_and_ocr_confidence(self):
        pages = [Page(TEXT.split("Wire")[0], "pdf_text"),
                 Page("Wire" + TEXT.split("Wire")[1], "pdf_ocr", (90, 92))]
        with patch("invoices.pipeline.ingest", return_value=pages):
            result = extract(Path("test"), lambda text: ANSWER)
        self.assertFalse(result["needs_review"])
        self.assertEqual(result["scores"]["components"]["ocr"], 91)
        evidence = result["evidence"]["total_amount"][0]
        self.assertEqual((evidence["page"], evidence["method"]), (2, "pdf_ocr"))

    def test_only_sparse_pdf_page_is_rendered(self):
        with patch("invoices.ingestion.run", side_effect=["Pages: 2", TEXT, "header", ""]), \
                patch("invoices.ingestion.ocr", return_value=Page("scan", "pdf_ocr")) as reader:
            pages = pdf_pages(Path("invoice"), Path("temp"))
        reader.assert_called_once()
        self.assertEqual([p.method for p in pages], ["pdf_text", "pdf_ocr"])

    def test_printed_conflict_keeps_original_total(self):
        with patch("invoices.pipeline.ingest", return_value=[Page(TEXT.replace("21.", "22."), "pdf_text")]):
            result = extract(Path("test"), lambda _: json.dumps(dict(DATA, total_amount="22.00")))
        self.assertEqual(result["total_amount"], "22.00")
        self.assertIn("total_mismatch", result["routing"]["conflicts"])
        self.assertTrue(result["needs_review"])

    def test_empty_input_does_not_spend_tokens(self):
        generate = Mock()
        with patch("invoices.pipeline.ingest", return_value=[Page("", "image_ocr")]):
            with self.assertRaises(ValueError):
                extract(Path("test"), generate)
        generate.assert_not_called()

    def test_truncated_completion_fails(self):
        choice = {"message": {"content": ANSWER}, "finish_reason": "length"}
        with patch("invoices.openrouter.request", return_value={"choices": [choice]}):
            with self.assertRaisesRegex(ProviderError, "incomplete_output"):
                complete(TEXT, MODELS[0], "fake")

    def test_duplicate_keys_fail_closed(self):
        with patch("invoices.pipeline.ingest", return_value=[Page(TEXT, "pdf_text")]):
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                extract(Path("test"), lambda _: '{"currency":"USD",' + ANSWER[1:])

    def test_collisions_fail_before_inference(self):
        with redirect_stderr(StringIO()), patch("invoices.cli.complete") as generate:
            with self.assertRaises(SystemExit):
                main(["a.pdf", "A.jpg"])
            generate.assert_not_called()

    def test_failed_write_preserves_existing_result(self):
        with TemporaryDirectory() as folder:
            target = Path(folder) / "one.json"
            target.write_text("original")
            with self.assertRaises(TypeError):
                write_result(target, {"invalid": object()})
            self.assertEqual(target.read_text(), "original")
            self.assertEqual(list(Path(folder).iterdir()), [target])

    def test_batch_continues_and_redacts_errors(self):
        logs = StringIO()
        choice = {"message": {"content": ANSWER}, "finish_reason": "stop"}
        response = {"choices": [choice], "usage": {"cost": 0.001}}
        with TemporaryDirectory() as folder, redirect_stderr(logs), \
                patch.dict("os.environ", OPENROUTER_API_KEY="fake-secret"), \
                patch("invoices.pipeline.ingest", side_effect=[
                    ValueError("private-name.pdf"), [Page(TEXT, "pdf_text")]]), \
                patch("invoices.openrouter.request", return_value=response):
            self.assertEqual(main(["--output", folder, "private-name.pdf", "ok.png"]), 1)
            self.assertFalse((Path(folder) / "private-name.json").exists())
            result = json.loads((Path(folder) / "ok.json").read_text())
            self.assertEqual(result["invoice_number"], "AA-0004")
        for value in ["private-name", "fake-secret", "Blue Bird", "AA-0004"]:
            self.assertNotIn(value, logs.getvalue())
        events = [json.loads(line) for line in logs.getvalue().splitlines()]
        self.assertEqual(len({e["run_id"] for e in events}), 1)
        self.assertEqual(len({e["document_id"] for e in events}), 2)
        self.assertEqual(events[-2]["cost"], 0.001)
