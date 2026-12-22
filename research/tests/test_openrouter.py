"""Mock all network boundaries, including when a real API key exists locally."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from benchmark import cases
from invoices import openrouter
import openrouter_inputs as trial
from run_ingestion import FIXTURES
from score_hosted import evaluate
from semantic_inputs import PROMPT

MODEL = "test/model:free"


class ProviderTests(TestCase):
    def test_only_explicit_free_models(self):
        with patch.object(openrouter, "request") as request:
            for name in ("openrouter/free", "test/paid", "test/paid:free:online", ""):
                with self.assertRaises(openrouter.ProviderError):
                    openrouter.complete(name, PROMPT, "text", "dummy")
            request.assert_not_called()
            entry = {"id": MODEL, "pricing": {"prompt": "0", "completion": "0"},
                     "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]}}
            request.return_value = {"data": [entry, dict(entry, id="vendor/other:free",
                                                        pricing={"prompt": "0", "completion": "1"})]}
            self.assertEqual(openrouter.free_models(), [MODEL])

    def test_missing_key_fails_before_network(self):
        with patch.dict("os.environ", {"OPENROUTER_API_KEY": ""}), patch.object(trial, "free_models") as get:
            with self.assertRaises(openrouter.ProviderError):
                trial.main()
            get.assert_not_called()

    def test_fixed_endpoint_and_no_redirect_or_error_body(self):
        with patch.object(openrouter, "HTTPSConnection") as conn:
            reply = conn.return_value.getresponse.return_value
            for code in (302, 401, 429, 503):
                reply.status = code
                with self.assertRaisesRegex(openrouter.ProviderError, f"^http_{code}$"):
                    openrouter.complete(MODEL, PROMPT, "private", "dummy")
            conn.assert_called_with("openrouter.ai", timeout=90, context=openrouter.tls_context())
            reply.read.assert_not_called()

    def test_only_prompt_and_text_sent_to_model(self):
        with patch.object(openrouter, "request") as request:
            request.return_value = {"model": MODEL, "choices": [
                {"finish_reason": "stop", "message": {"content": "{}"}}],
                "usage": {"cost": 0, "prompt_tokens": 42, "completion_tokens": 2}}
            result = openrouter.complete(MODEL, PROMPT, "transcript", "dummy")
            self.assertEqual(result["input_tokens"], 42)
            payload = request.call_args.args[1]
            self.assertEqual([m["content"] for m in payload["messages"]], [PROMPT, "transcript"])
            self.assertEqual(payload["provider"]["max_price"], {"prompt": 0, "completion": 0})
            request.return_value["usage"]["cost"] = 1
            with self.assertRaisesRegex(openrouter.ProviderError, "unexpected_cost"):
                openrouter.complete(MODEL, PROMPT, "transcript", "dummy")

    def test_partial_output_retains_usage_and_discards_content(self):
        with patch.object(openrouter, "request") as request:
            request.return_value = {"model": MODEL, "choices": [
                {"finish_reason": "length", "message": {"content": "partial"}}],
                "usage": {"completion_tokens": 4096, "prompt_tokens": 50}}
            result = openrouter.complete(MODEL, PROMPT, "text", "dummy")
            self.assertEqual(result["finish_reason"], "length")
            self.assertEqual(result["error"], "incomplete_output")
            self.assertEqual(result["output_tokens"], 4096)
            self.assertNotIn("answer", result)

    def test_dns_and_tls_errors_are_distinct_and_redacted(self):
        with patch.object(openrouter, "HTTPSConnection") as conn:
            for exception, code in ((openrouter.gaierror, "dns_failure"),
                                    (openrouter.ssl.SSLCertVerificationError, "certificate_verification_failed")):
                conn.return_value.request.side_effect = exception("do not log")
                with self.assertRaisesRegex(openrouter.ProviderError, f"^{code}$"):
                    openrouter.complete(MODEL, PROMPT, "invoice", "dummy")

    def test_selection_limits_and_stable_order(self):
        available = [MODEL, "b/one:free", "c/two:free", "d/three:free"]
        self.assertEqual(trial.select(available, []), trial.select(available[::-1], []))
        for requested in (available, [MODEL, MODEL], ["not/available:free"]):
            with self.assertRaises(openrouter.ProviderError):
                trial.select(available, requested)

    def test_auth_stop_and_resume(self):
        rows = [{"id": "a", "text": "one"}, {"id": "b", "text": "two"}]
        with TemporaryDirectory() as tmp, patch.object(trial, "ROOT", Path(tmp)), \
                patch.object(trial, "complete") as call, patch.object(trial, "sleep"), \
                redirect_stdout(StringIO()) as log:
            call.side_effect = [{"answer": "{}"}, openrouter.ProviderError("http_401"), {"answer": "{}"}]
            with self.assertRaises(openrouter.ProviderError):
                trial.generate(rows, [MODEL], "dummy")
            self.assertFalse((Path(tmp) / "models.json").exists())
            trial.generate(rows, [MODEL], "dummy")
            self.assertEqual(call.call_count, 3)
            self.assertNotIn("dummy", log.getvalue())

    def test_throttled_model_does_not_block_other_models(self):
        rows = [{"id": str(i), "text": str(i)} for i in range(3)]
        with TemporaryDirectory() as tmp, patch.object(trial, "ROOT", Path(tmp)), \
                patch.object(trial, "complete") as call, patch.object(trial, "sleep"), \
                redirect_stdout(StringIO()):
            good = {"answer": "{}"}
            call.side_effect = [openrouter.ProviderError("http_429"), good] * 2 + [good]
            trial.generate(rows, [MODEL, "other/model:free"], "dummy")
            self.assertEqual(call.call_count, 5)
            self.assertEqual(json.loads(trial.cache_path(MODEL, rows[-1]).read_text())["error"],
                             "skipped_throttled")
            self.assertEqual(json.loads(trial.cache_path("other/model:free", rows[-1]).read_text()), good)

    def test_failures_count_and_review_labels_stay_local(self):
        raw = json.loads((FIXTURES / "manifest.json").read_text())["cases"]
        sources = {c["doc_id"]: dict(id=c["doc_id"], text="example") for c in raw}
        review = cases("review")
        with TemporaryDirectory() as tmp, patch.object(trial, "ROOT", Path(tmp)):
            for source in sources.values():
                trial.cache_path(MODEL, source).write_text(json.dumps(
                    {"answer": "invalid sensitive answer", "inference_ms": 10}))
            for case in review:
                answer = {k: v for k, v in case["expected"].items() if k != "needs_review"}
                trial.cache_path(MODEL, case).write_text(json.dumps(
                    {"answer": json.dumps(answer), "inference_ms": 10}))
            metrics, report = evaluate(MODEL, raw, sources, review)
            self.assertEqual(metrics["provider_calls"], 10)
            self.assertEqual(metrics["raw_documents"], 5)
            self.assertEqual(metrics["raw_headers_expected"], 40)
            self.assertEqual(metrics["failed"], 6)
            self.assertEqual(metrics["valid_outputs"], 4)
            self.assertNotIn("valid_header_accuracy", metrics)
            self.assertEqual(metrics["review_exact"], 4)
            self.assertNotIn("raw_median_ms", metrics)
            self.assertEqual(metrics["raw_timed_documents"], 0)
            self.assertNotIn("sensitive", json.dumps(report))
            self.assertNotIn(review[0]["expected"]["vendor_name"], json.dumps(report))
