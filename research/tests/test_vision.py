import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from benchmark import cases
from invoices.validation import verify
from score_vision import choose, merge
from test_extraction import candidate
import vision_inputs as vision


class VisionTests(TestCase):
    def test_no_fallback_for_ready_or_conflicting_invoices(self):
        for strategy in ("text", "full_fallback", "crop_fallback", "hybrid"):
            for decision in ("accept", "human_review"):
                self.assertIsNone(choose(strategy, decision))
        self.assertEqual(choose("direct", "accept"), "full")
        self.assertEqual(choose("hybrid", "selective_vision"), "crop")
        self.assertEqual(choose("hybrid", "full_vision"), "full")

    def test_patch_cannot_overwrite_supported_fields(self):
        case = cases("review")[0]
        invoice = candidate(case)
        invoice.tax_amount = None
        result = verify(invoice, case["text"], 1, "text", image_available=True)
        job = {"variant": "crop", "fields": ["tax_amount"]}
        updated = merge(invoice, result, job, '{"tax_amount": "0.00"}')
        self.assertEqual(updated.tax_amount, 0)
        self.assertIsNone(invoice.tax_amount)
        for bad in ('{}', '{"tax_amount":"0","invoice_number":"999"}',
                    '{"tax_amount":0,"tax_amount":7}'):
            with self.assertRaises(ValueError):
                merge(invoice, result, job, bad)

    def test_correcting_one_row_must_keep_verified_rows(self):
        case = cases("review")[0]
        invoice = candidate(case)
        invoice.line_items.append(invoice.line_items[0].model_copy(update={"quantity": None}))
        result = verify(invoice, case["text"], 1, "text", image_available=True)
        with self.assertRaisesRegex(ValueError, "verified line"):
            merge(invoice, result, {"variant": "crop", "fields": vision.targets(result)},
                  json.dumps({k: [] if k == "line_items" else None for k in vision.targets(result)}))

    def test_checked_images_only_and_cache_reuse(self):
        with TemporaryDirectory() as folder, patch.object(vision, "ROOT", Path(folder)), \
                patch.object(vision, "complete", return_value={"answer": "{}"}) as call:
            source = Path(folder) / "page.jpg"
            source.write_bytes(b"image")
            job = dict(id="public", model=vision.MODELS[0], variant="full", files=[source.name],
                       prompt=vision.FULL, hashes=[hashlib.sha256(b"image").hexdigest()])
            vision.send(job, "dummy")
            vision.send(job, "dummy")
            call.assert_called_once()
            self.assertTrue(call.call_args.args[2][0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
            source.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                vision.send(dict(job, id="new"), "dummy")
            call.assert_called_once()

    def test_minor_text_differences_do_not_allow_a_quantity_change(self):
        from score_vision import same_line
        original = candidate(cases("review")[0]).line_items[0]
        original.description = "Cable 15W, 20 m"
        edited = original.model_copy(update={"description": "Cable 15w 20 m"})
        self.assertTrue(same_line(original, edited))
        edited.quantity += 1
        self.assertFalse(same_line(original, edited))
        self.assertFalse(same_line(original, original.model_copy(update={"description": "Cable 15W, 2 m"})))

    def test_normalize_only_unambiguous_money_grouping(self):
        from score_vision import normalize_grouping
        patch = {"tax_amount": "1,234.56", "subtotal": "1,23", "invoice_number": "1,234.56"}
        normalize_grouping(patch)
        self.assertEqual(patch["tax_amount"], "1234.56")
        self.assertEqual(patch["subtotal"], "1,23")
        self.assertEqual(patch["invoice_number"], "1,234.56")
