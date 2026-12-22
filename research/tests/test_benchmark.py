"""Scorer calibration and dataset invariants. No model or exercise inputs."""

from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import benchmark
from benchmark import FIXTURES, SPLITS, cases, inputs, items, normalize, score, unique_keys


class BenchmarkTests(unittest.TestCase):
    def test_pinned_raw_documents(self):
        folder = FIXTURES / "raw"
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        for case in manifest["cases"]:
            with self.subTest(case=case["doc_id"]):
                digest = hashlib.sha256((folder / case["file"]).read_bytes()).hexdigest()
                self.assertEqual(digest, case["sha256"])

    def test_pinned_corpus_and_disjoint_splits(self):
        raw = (FIXTURES / "hyperbots.jsonl").read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "9b9fdd5f83b9e1bb9311f9046e61770f1ee979b502b955afd4047dfb4e3e769d",
        )
        layouts = {row["id"]: row["layout"] for row in map(json.loads, raw.splitlines())}
        dev, holdout = inputs(cases("dev")), inputs(cases("holdout"))
        self.assertTrue(dev.keys().isdisjoint(holdout))
        self.assertEqual(dev.keys() | holdout.keys(), layouts.keys())
        for split, count in [(dev, 8), (holdout, 32)]:
            frequencies = Counter(layouts[key] for key in split)
            self.assertEqual(sorted(frequencies.values()), [count] * 5)
            self.assertTrue(all(isinstance(text, str) and text.strip() for text in split.values()))

    def test_clean_reference_arithmetic(self):
        for row in cases("dev") + cases("holdout"):
            with self.subTest(case=row["id"]):
                gold = row["expected"]
                lines = items(gold["line_items"])
                self.assertNotIn(None, lines)
                subtotal = normalize("subtotal", gold["subtotal"])
                self.assertEqual(sum(item[3] for item in lines.elements()), subtotal)
                self.assertEqual(
                    subtotal + normalize("tax_amount", gold["tax_amount"]),
                    normalize("total_amount", gold["total_amount"]),
                )

    def test_perfect_predictions_calibrate_all_splits(self):
        for split in SPLITS:
            rows = cases(split)
            report = score(rows, {row["id"]: row["expected"] for row in rows})
            self.assertEqual(report["exact_documents"], len(rows))
            self.assertEqual(report["header_accuracy"], 1)
            self.assertEqual(report["line_items"]["f1"], 1)

    def test_cent_error_and_wrong_invoice_number_are_misses(self):
        row = cases("review")[0]
        prediction = dict(row["expected"], total_amount="40.01", invoice_number="BP-7")
        report = score([row], {row["id"]: prediction})
        self.assertEqual(report["header_accuracy"], 6 / 8)
        self.assertEqual(report["errors"][row["id"]], ["invoice_number", "total_amount"])

    def test_grouping_and_invalid_amounts(self):
        self.assertEqual(normalize("subtotal", "1,000.00"), 1000)
        for invalid in ["1,00", "NaN", True, None]:
            with self.assertRaises(ValueError):
                normalize("subtotal", invalid)

    def test_line_order_and_duplicate_penalty(self):
        row = cases("dev")[0]
        lines = row["expected"]["line_items"]
        prediction = dict(row["expected"], line_items=lines[::-1])
        self.assertEqual(score([row], {row["id"]: prediction})["exact_documents"], 1)
        prediction["line_items"].append(lines[0])
        report = score([row], {row["id"]: prediction})
        self.assertEqual(report["line_items"]["f1"], 8 / 9)
        self.assertEqual(report["exact_documents"], 0)

    def test_review_and_missing_data(self):
        rows = cases("review")
        predictions = {row["id"]: row["expected"].copy() for row in rows}
        predictions["case-01"]["needs_review"] = True
        predictions["case-02"].update(needs_review=False, total_amount="113.00")
        predictions["case-03"]["invoice_number"] = "PO-7821"
        del predictions["case-04"]["needs_review"]
        del predictions["case-04"]["invoice_date"]
        report = score(rows, predictions)
        self.assertEqual(report["review"], {"missed": 1, "unnecessary": 1, "missing_decision": 1})
        self.assertEqual(report["exact_documents"], 0)
        self.assertEqual(report["errors"]["case-03"], ["invoice_number"])
        self.assertIn("invoice_date", report["errors"]["case-04"])

    def test_reject_incomplete_extra_or_duplicate_ids(self):
        rows = cases("review")
        for predictions in [{}, {**inputs(rows), "extra": {}}]:
            with self.assertRaises(ValueError):
                score(rows, predictions)
        with self.assertRaises(ValueError):
            json.loads('{"same": {}, "same": {}}', object_pairs_hook=unique_keys)

    def test_review_cli_fails_on_false_acceptance(self):
        predictions = {row["id"]: row["expected"] for row in cases("review")}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "predictions.json"
            command = [
                sys.executable, benchmark.__file__, "score",
                "--split", "review", "--predictions", str(path),
            ]
            for decision, exit_code in [(True, 0), (False, 1)]:
                predictions["case-02"]["needs_review"] = decision
                path.write_text(json.dumps(predictions), encoding="utf-8")
                result = subprocess.run(command, text=True, capture_output=True)
                self.assertEqual(result.returncode, exit_code, result.stderr)
                self.assertEqual(json.loads(result.stdout)["review"]["missed"], exit_code)
