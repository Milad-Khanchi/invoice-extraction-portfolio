"""Isolate the opt-in paid path from the existing free trial."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from benchmark import cases
from invoices import openrouter
import paid_inputs as trial
from run_ingestion import FIXTURES
from score_hosted import evaluate


class PaidTests(TestCase):
    def test_explicit_paid_route_records_charge(self):
        model = trial.PAID_MODELS[0]
        with patch.object(openrouter, "request") as call:
            call.return_value = {"model": model, "choices": [
                {"finish_reason": "stop", "message": {"content": "{}"}}],
                "usage": {"cost": 0.00071, "prompt_tokens": 100, "completion_tokens": 90}}
            with self.assertRaises(openrouter.ProviderError):
                openrouter.complete(model, "prompt", "text", "dummy")
            with self.assertRaises(openrouter.ProviderError):
                openrouter.complete("unknown/model", "prompt", "text", "dummy", paid=True)
            call.assert_not_called()
            response = openrouter.complete(model, "prompt", "text", "dummy", paid=True)
            self.assertEqual(response["cost_usd"], 0.00071)
            self.assertNotIn("provider", call.call_args.args[1])
            self.assertEqual(call.call_args.args[1]["reasoning"], {"effort": "none"})

    def test_incomplete_costs_and_replay(self):
        raw = json.loads((FIXTURES / "manifest.json").read_text())["cases"]
        sources = {c["doc_id"]: dict(id=c["doc_id"], text="example") for c in raw}
        review = cases("review")
        records = list(sources.values()) + [dict(id=r["id"], text=r["text"]) for r in review]
        with TemporaryDirectory() as tmp, patch.object(trial, "ROOT", Path(tmp)), \
                patch.object(trial, "complete") as call, redirect_stdout(StringIO()):
            call.return_value = dict(error="incomplete_output", inference_ms=5, input_tokens=10,
                                     output_tokens=20, cost_usd=0.001)
            trial.generate(records, trial.PAID_MODELS, "dummy")
            trial.generate(records, trial.PAID_MODELS, "dummy")
            self.assertEqual(call.call_count, 40)
            model = trial.PAID_MODELS[0]
            metrics, _ = evaluate(model, raw, sources, review, trial)
            self.assertAlmostEqual(metrics["api_cost_usd"], 0.01)
            self.assertEqual(metrics["failed"], 10)
            trial.cache_path(model, records[0]).write_text('{"error":"http_429","inference_ms":5}')
            metrics, _ = evaluate(model, raw, sources, review, trial)
            self.assertEqual(metrics["cost_records"], 9)
            self.assertNotIn("api_cost_usd", metrics)
            self.assertAlmostEqual(metrics["reported_cost_usd"], 0.009)

    def test_dev_split_sends_text_only_and_tracks_false_acceptance(self):
        rows = trial.dev_records()
        self.assertEqual(len(rows), 40)
        self.assertTrue(all(set(r) == {"id", "text"} for r in rows))
        self.assertEqual(rows[-1]["id"], "syn-inv-0040")
        from score_hosted import score_dev
        records = cases("dev")[:2]
        predictions = {r["id"]: dict(r["expected"], needs_review=False) for r in records}
        predictions[records[1]["id"]]["invoice_number"] = "wrong"
        observations = [dict(elapsed_ms=100, cost_usd=0.01, input_tokens=50, output_tokens=25,
                             failed=False) for _ in records]
        metrics, _ = score_dev(records, predictions, observations)
        self.assertEqual(metrics["false_accepts"], 1)
        self.assertEqual(metrics["correct_accepts"], 1)
        self.assertAlmostEqual(metrics["api_usd_per_correct_accept"], 0.02)
