import json
import unittest

from benchmark import cases
from compare_semantic import score, summarize
from invoices.extraction import decode
from invoices.validation import verify


def candidate(case):
    # Simulate a model response independently of the verifier and routing policy.
    fields = {key: value for key, value in case["expected"].items() if key != "needs_review"}
    return decode(json.dumps(fields))


class ExtractionTests(unittest.TestCase):
    def test_accept_only_a_single_fenced_json_object(self):
        value = candidate(cases("review")[0])
        block = "```json\n" + value.model_dump_json() + "\n```"
        self.assertEqual(decode(block), value)
        for invalid in ("Here is the answer " + block, block + block, block + " extra",
                        "```json\n{\"total\": 1, \"total\": 2}\n```"):
            with self.assertRaises(ValueError):
                decode(invalid)

    def test_review_contract(self):
        for case in cases("review"):
            with self.subTest(case=case["id"]):
                result = verify(candidate(case), case["text"], 1, "text-llm")
                self.assertEqual(result["needs_review"], case["expected"]["needs_review"])
                if case["expected"]["invoice_number"] is None:
                    self.assertNotIn("invoice_number", result["evidence"])

    def test_model_identifier_preserves_zeros_with_unfamiliar_label(self):
        case = cases("review")[0]
        text = case["text"].replace("Invoice #: BP-0007", "Document reference: 0007")
        fields = candidate(case).model_dump(mode="json")
        fields["invoice_number"] = "0007"
        result = verify(decode(json.dumps(fields)), text, 1, "text-llm")
        self.assertEqual(result["invoice_number"], "0007")
        self.assertIn("Document reference", result["evidence"]["invoice_number"][0]["excerpt"])
        self.assertFalse(result["needs_review"])

    def test_total_mismatch_overrides_high_coverage(self):
        case = cases("review")[1]
        text = case["text"]
        result = verify(candidate(case), text, 1, "text-llm")
        self.assertEqual(result["total_amount"], "119.00")
        self.assertGreater(result["scores"]["overall"], 80)
        self.assertEqual(result["review_reasons"][0]["code"], "total_mismatch")
        self.assertTrue(result["needs_review"])

    def test_ambiguous_date_has_partial_evidence(self):
        case = cases("review")[3]
        text = case["text"]
        result = verify(candidate(case), text, 1, "text-llm")
        self.assertIsNone(result["invoice_date"])
        self.assertEqual(result["scores"]["fields"]["invoice_date"], 50)

    def test_unsupported_description_blocks_acceptance(self):
        case = cases("review")[0]
        text = case["text"]
        invoice = candidate(case)
        invoice.line_items[0].description = "Invented"
        result = verify(invoice, text, 1, "llm")
        self.assertTrue(result["needs_review"])
        self.assertEqual(result["scores"]["fields"]["line_items[0].description"], 0)

    def test_purchase_order_is_not_invoice_evidence(self):
        case = cases("review")[2]
        invoice = candidate(case)
        invoice.invoice_number = "PO-7821"
        result = verify(invoice, case["text"], 1, "text-llm")
        self.assertTrue(result["needs_review"])
        self.assertEqual(result["scores"]["fields"]["invoice_number"], 0)
        text = case["text"].replace("Purchase order:", "Invoice number:")
        self.assertFalse(verify(invoice, text, 1, "text-llm")["needs_review"])

    def test_omitted_parenthetical_description_requires_review(self):
        case = cases("review")[0]
        text = case["text"].replace("Cable |", "Cable (4) |")
        invoice = candidate(case)
        result = verify(invoice, text, 1, "text-llm")
        self.assertTrue(result["needs_review"])
        self.assertEqual(result["scores"]["fields"]["line_items[0].description"], 0)
        invoice.line_items[0].description = "Cable (4)"
        self.assertFalse(verify(invoice, text, 1, "text-llm")["needs_review"])

    def test_missing_page_and_duplicate_rows(self):
        case = cases("review")[0]
        text = case["text"]
        invoice = candidate(case)
        invoice.line_items *= 2
        result = verify(invoice, text, 2, "llm")
        self.assertEqual(result["scores"]["page_coverage"], 50)
        self.assertEqual(result["scores"]["fields"]["line_items[1].total"], 0)

    def test_reject_duplicate_keys_numeric_ids_and_extra_fields(self):
        valid = candidate(cases("review")[0]).model_dump(mode="json")
        self.assertEqual(decode(json.dumps(valid)).invoice_number, "BP-0007")
        for invalid in ['{"currency":"USD",' + json.dumps(valid)[1:],
                        json.dumps(dict(valid, invoice_number=7)), json.dumps(dict(valid, extra=True))]:
            with self.assertRaises(ValueError):
                decode(invalid)

    def test_scoring_counts_failures_and_excludes_derivatives(self):
        case = {"doc_id": "example", "expected": dict(cases("review")[0]["expected"],
                tax="0", total="40", should_flag=True, lines=[{"description": "Cable", "amount": 40}])}
        bad = score(case, {})
        bad.update(failed=True, elapsed_ms=1, input_tokens=0, output_tokens=0)
        metrics = summarize([bad, dict(bad, paired_format=True)])
        self.assertEqual(metrics["documents"], 1)
        self.assertEqual(metrics["headers_correct"], 0)
        self.assertEqual(metrics["line_f1"], 0)
        self.assertEqual(metrics["reviews"], 1)
        self.assertEqual(metrics["schema_failures"], 1)

    def test_extra_row_prevents_exact_match(self):
        raw = cases("review")[0]
        expected = dict(raw["expected"], tax="0", total="40", should_flag=False,
                        lines=[{"description": "Cable", "amount": 40}])
        result = dict(raw["expected"], line_items=raw["expected"]["line_items"] * 2)
        scored = score({"doc_id": "example", "expected": expected}, result)
        self.assertEqual(scored["rows_correct"], 1)
        self.assertFalse(scored["exact"])
        self.assertTrue(scored["false_accept"])
