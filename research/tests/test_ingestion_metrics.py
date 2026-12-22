"""Check row evidence and paired-format accounting."""

from unittest import TestCase

from track_ingestion import count_rows, summarize


class IngestionMetricsTests(TestCase):
    def test_table_delimiters_duplicate_lines_and_amount_boundaries(self):
        reference = {"description": "Service fee", "amount": 25.50}
        text = "| Service  fee | 1 | 25.50 | 25.50 |".replace("|", " ")
        self.assertEqual(count_rows(text, [reference, reference]), 1)
        self.assertEqual(count_rows("Service fee 125.50", [reference]), 0)
        self.assertEqual(count_rows("Service fee\n25.50", [reference]), 0)

    def test_wrapper_does_not_inflate_image_quality(self):
        original = {
            "paired_format": False, "rows": 2, "retained": 1,
            "invoice_number_present": False, "route": "image_ocr", "elapsed_ms": 20,
        }
        wrapper = dict(original, paired_format=True, retained=2, invoice_number_present=True)
        result = summarize([original, wrapper])
        self.assertEqual(result["row_retention"], 0.5)
        self.assertEqual(result["ocr_row_retention"], 0.5)
        self.assertEqual(result["invoice_number_presence"], 0)
