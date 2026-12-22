from decimal import Decimal
from unittest import TestCase

from benchmark import cases
from invoices.routing import route
from invoices.validation import currency, verify
from test_extraction import candidate


class HybridTests(TestCase):
    def setUp(self):
        self.case = cases("review")[0]
        self.text = self.case["text"]
        self.invoice = candidate(self.case)

    def check(self, **kwargs):
        return verify(self.invoice, self.text, 1, "mock", **kwargs)

    def test_thresholds_and_override_priority(self):
        for score, decision in [(95, "accept"), (94.99, "selective_vision"),
                                (80, "selective_vision"), (79.99, "full_vision")]:
            actual = route(score, [], [], image_available=True, fallback_used=False)
            self.assertEqual(actual["decision"], decision)
        for conflict in ("total_mismatch", "identifier_conflict", "ambiguous_date"):
            actual = route(99, [conflict], [conflict], image_available=True, fallback_used=False)
            self.assertEqual(actual["decision"], "human_review")
        with self.assertRaises(ValueError):
            route(95, [], [], image_available=True, fallback_used=False, targeted=95)

    def test_ocr_optional_and_bounded(self):
        scores = self.check()["scores"]
        self.assertIsNone(scores["components"]["ocr"])
        self.assertNotIn("ocr", scores["weights"])
        self.assertEqual(scores["overall"], 100)
        result = self.check(ocr_confidence=20, image_available=True)
        self.assertEqual(result["scores"]["overall"], 92)
        self.assertEqual(result["routing"]["decision"], "selective_vision")
        self.assertTrue(result["needs_review"])
        self.assertEqual(self.check(ocr_confidence=20)["routing"]["decision"], "human_review")
        with self.assertRaises(ValueError):
            self.check(ocr_confidence=101)

    def test_high_score_does_not_hide_unsupported_amount(self):
        self.text = self.text.replace("Total USD 40.00", "Total USD 140.00")
        result = self.check(image_available=True)
        self.assertGreaterEqual(result["scores"]["overall"], 95)
        self.assertEqual(result["routing"]["decision"], "selective_vision")
        self.assertEqual(self.check(image_available=True, fallback_used=True)["routing"]["decision"],
                         "human_review")

    def test_explicit_conflict_suppresses_vision(self):
        self.text += "\nInvoice No. BP-999"
        self.assertEqual(self.check(image_available=True)["routing"]["decision"], "human_review")
        self.text = self.case["text"].replace("INVOICE", "Invoice\nNorthgate Office")
        self.assertEqual(self.check()["routing"]["decision"], "accept")

    def test_unreadable_page_requires_full_recovery(self):
        self.text = ""
        self.assertEqual(self.check(image_available=True)["routing"]["decision"], "full_vision")

    def test_balance_needs_arithmetic_and_no_competing_total_or_payment(self):
        self.text = self.text.replace("Total USD", "Balance Due USD")
        result = self.check()
        self.assertEqual(result["scores"]["fields"]["total_amount"], 50)
        self.assertFalse(result["needs_review"])
        for extra in ["Invoice Total USD 50.00", "Deposit USD 10.00", "Previous balance 1.00"]:
            result = verify(self.invoice, self.text + "\n" + extra, 1, "mock")
            self.assertTrue(result["needs_review"])

    def test_currency_symbols_and_tax_percentage(self):
        for symbol, code in [("A$", "AUD"), ("CA$", "CAD"), ("₹", "INR")]:
            with self.subTest(symbol=symbol):
                self.invoice.currency = code
                self.text = self.case["text"].replace("USD ", symbol).replace("Tax ", "GST/HST (5%) ")
                self.assertFalse(self.check()["needs_review"])
        self.assertIsNone(currency("A$1.00 and CA$2.00"))
        self.invoice.tax_amount = Decimal("5")
        self.assertEqual(self.check()["scores"]["fields"]["tax_amount"], 0)

    def test_ambiguous_model_guess_is_withheld(self):
        case = cases("review")[3]
        invoice = candidate(case)
        invoice.invoice_date = self.invoice.invoice_date
        result = verify(invoice, case["text"], 1, "mock", image_available=True)
        self.assertIsNone(result["invoice_date"])
        self.assertEqual(result["routing"]["decision"], "human_review")

    def test_date_role_and_numeric_context(self):
        self.text = self.text.replace("2026-03-01", "Mar 1, 2026").replace("2026-04-01", "April 1, 2026")
        self.assertFalse(self.check()["needs_review"])
        self.invoice.invoice_date = self.invoice.due_date
        self.assertTrue(self.check()["needs_review"])

    def test_confirmed_mismatch_stays_in_review_above_95(self):
        case = cases("review")[1]
        invoice = candidate(case)
        invoice.line_items *= 10
        invoice.subtotal = Decimal("1000.00")
        text = case["text"].replace("Subtotal 100.00", "Subtotal 1000.00")
        text += "\nDelivery | 1 | 100.00 | 100.00" * 9
        result = verify(invoice, text, 1, "mock", image_available=True)
        self.assertGreater(result["scores"]["overall"], 95)
        self.assertIn("total_mismatch", result["routing"]["conflicts"])
        self.assertEqual(result["routing"]["decision"], "human_review")

    def test_threshold_replay_includes_failed_predictions(self):
        from routing_metrics import sweep
        rows = [
            {"id": "wrong", "failed": False, "scores": {"overall": 92},
             "routing": route(92, [], [], image_available=True, fallback_used=False)},
            {"id": "absent", "failed": True},
        ]
        results = sweep(rows, {"wrong", "absent"})
        self.assertEqual(results[0]["false_accepts"], 1)
        self.assertEqual(results[1]["false_accepts"], 0)
        self.assertEqual(results[1]["selective_vision"], 1)
        self.assertTrue(all(r["failed"] == 1 for r in results))
