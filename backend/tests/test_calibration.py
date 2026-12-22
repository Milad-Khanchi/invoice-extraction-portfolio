from unittest import TestCase

from calibration_cases import controls
from invoices.extraction import Invoice
from invoices.validation import verify
from invoices.vision import targets


class CalibrationTests(TestCase):
    def setUp(self):
        self.cases = {name: (text, data, decision) for name, text, data, decision in controls()}

    def evaluate(self, name, **changes):
        text, data, _ = self.cases[name]
        return verify(Invoice.model_validate({**data, **changes}), text, 1, ["pdf_text"],
                      image_available=True)

    def test_development_routes(self):
        for name, (_, _, expected) in self.cases.items():
            with self.subTest(name=name):
                result = self.evaluate(name)
                actual = result["routing"]["decision"]
                if actual.endswith("_vision"):
                    self.assertTrue(targets(result))
                    actual = "vision"
                self.assertEqual(actual, expected)

    def test_exclusions_remove_inferred_values_and_keep_evidence(self):
        result = self.evaluate("inferred_row")
        self.assertEqual(result["line_items"], [])
        self.assertIn("line_items", result["scores"]["not_applicable"])
        self.assertNotIn("line_items", result["scores"]["weights"])
        self.assertNotIn("subtotal_mismatch", result["scores"]["checks"])
        self.assertEqual(result["scores"]["checks"]["total_mismatch"], "pass")
        self.assertIn("not shown", result["evidence"]["line_items"][0]["excerpt"])
        result = self.evaluate("absent_date", due_date="2026-05-31")
        self.assertIsNone(result["due_date"])
        self.assertIn("due_date", result["scores"]["not_applicable"])

    def test_split_tax_requires_both_components(self):
        result = self.evaluate("split_tax")
        self.assertEqual(len(result["evidence"]["tax_amount"]), 2)
        self.assertEqual(self.evaluate("split_tax", tax_amount="5")["scores"]["fields"]["tax_amount"], 0)

    def test_omission_never_waives_total_check(self):
        result = self.evaluate("absent_rows", total_amount="125.00")
        self.assertTrue(result["needs_review"])
        self.assertEqual(result["scores"]["checks"]["total_mismatch"], "fail")
