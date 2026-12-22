"""Run the real SDK against an in-memory exporter, never a Langfuse workspace."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from langfuse import Langfuse
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from invoices import cli, tracing
from invoices.api.main import app
from invoices.ingestion import Page
from invoices.openrouter import MODELS, complete, complete_vision
from invoices.provider import ProviderError
from test_pipeline import ANSWER, TEXT


def response(finish="stop"):
    return {"choices": [{"message": {"content": ANSWER}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 10, "cost": 0.0002,
                      "private": "invoice-secret"}}


class TraceTests(TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", LANGFUSE_ENABLED="1", LANGFUSE_CAPTURE_CONTENT="0",
                                     MODEL=MODELS[0],
                                     INVOICE_MODE="local", VISION="0", OPENROUTER_API_KEY="test-key"))
        self.request = self.enterContext(patch("invoices.openrouter.request", return_value=response()))
        self.logs = self.enterContext(redirect_stderr(StringIO()))
        self.export = InMemorySpanExporter()
        self.sdk = Langfuse(public_key="pk-lf-" + uuid4().hex, secret_key="sk-lf-test",
                            base_url="http://localhost:3000", tracer_provider=TracerProvider(),
                            span_exporter=self.export)
        self.addCleanup(self.sdk.shutdown)
        self.client = self.enterContext(patch("invoices.tracing._client", return_value=self.sdk))

    def spans(self):
        self.sdk.flush()
        spans = self.export.get_finished_spans()
        serialized = "".join(span.to_json() for span in spans) + self.logs.getvalue()
        for secret in ("invoice-secret", "Blue Bird", "test-key", "AA-0004", "private.pdf",
                       "Return one JSON", "aW52b2ljZS1zZWNyZXQ=", "exception.stacktrace"):
            self.assertNotIn(secret, serialized)
        return spans

    def test_opt_in_shows_messages_and_answers_without_images_or_keys(self):
        with patch.dict("os.environ", LANGFUSE_CAPTURE_CONTENT="1"), \
                tracing.document(uuid4().hex, uuid4().hex):
            _, metrics = complete(TEXT, MODELS[0], "test-key")
            complete_vision([b"invoice-secret"], MODELS[0], "test-key")
        self.sdk.flush()
        text, vision, root = self.export.get_finished_spans()
        for span in (root, text, vision):
            self.assertIn("Return one JSON", span.attributes["langfuse.observation.input"])
            self.assertIn("AA-0004", span.attributes["langfuse.observation.output"])
            for secret in ("test-key", "invoice-secret", "aW52b2ljZS1zZWNyZXQ=", "data:image"):
                self.assertNotIn(secret, span.to_json())
        self.assertIn("Blue Bird", text.attributes["langfuse.observation.input"])
        self.assertIn("image pages omitted", vision.attributes["langfuse.observation.input"])
        self.assertNotIn("Blue Bird", str(metrics))

    def test_failure_retry_and_vision_share_one_trace(self):
        run_id, doc_id = uuid4().hex, uuid4().hex
        self.request.side_effect = [ProviderError("http_429"), response(), response()]
        with tracing.document(run_id, doc_id):
            with self.assertRaises(ProviderError):
                complete(TEXT, MODELS[0], "test-key")
            complete(TEXT, MODELS[0], "test-key")
            complete_vision([b"invoice-secret"], MODELS[0], "test-key")
        failed, retry, vision, root = self.spans()
        self.assertEqual(root.context.trace_id, int(doc_id, 16))
        self.assertIn(run_id, str(root.attributes))
        for number, child in enumerate([failed, retry, vision], 1):
            self.assertEqual(child.parent.span_id, root.context.span_id)
            self.assertEqual(child.context.trace_id, root.context.trace_id)
            self.assertEqual(child.attributes["langfuse.observation.metadata.attempt"], str(number))
            self.assertEqual(child.attributes["langfuse.observation.type"], "generation")
        self.assertEqual(vision.name, "openrouter.vision")
        self.assertIn("http_429", str(failed.attributes))
        self.assertNotIn("langfuse.observation.cost_details", failed.attributes)
        self.assertNotIn("langfuse.observation.usage_details", failed.attributes)
        self.assertEqual(json.loads(retry.attributes["langfuse.observation.cost_details"]), {"total": 0.0002})
        self.assertEqual(json.loads(retry.attributes["langfuse.observation.usage_details"]),
                         {"input": 50, "output": 10})

    def test_truncation_keeps_charge_and_unknown_error_is_redacted(self):
        self.request.side_effect = [response("length"), ProviderError("invoice-secret")]
        for _ in range(2):
            with self.assertRaises(ProviderError):
                complete(TEXT, MODELS[0], "test-key")
        truncated, first, unknown, second = self.spans()
        self.assertNotEqual(first.context.trace_id, second.context.trace_id)
        self.assertIn("incomplete_output", str(truncated.attributes))
        self.assertIn("langfuse.observation.cost_details", truncated.attributes)
        self.assertIn("request_failed", str(unknown.attributes))

    def test_no_spans_for_disabled_or_empty_work(self):
        with tracing.document(uuid4().hex, uuid4().hex):
            pass
        with patch.dict("os.environ", LANGFUSE_ENABLED="0"):
            self.assertEqual(complete(TEXT, MODELS[0], "test-key")[0], ANSWER)
        self.client.assert_not_called()
        self.assertEqual(len(self.spans()), 0)

    def test_export_outage_does_not_repeat_inference(self):
        with patch.object(self.export, "export", return_value=SpanExportResult.FAILURE) as export:
            self.assertEqual(complete(TEXT, MODELS[0], "test-key")[0], ANSWER)
            self.sdk.flush()
            export.assert_called()
        self.request.assert_called_once()

    def test_sdk_failures_do_not_change_calls(self):
        broken = Mock()
        child = broken.start_observation.return_value.start_observation.return_value
        child.update.side_effect = child.end.side_effect = RuntimeError("invoice-secret")
        self.client.side_effect = [RuntimeError("invoice-secret"), broken]
        for _ in range(2):
            self.assertEqual(complete(TEXT, MODELS[0], "test-key")[0], ANSWER)
        self.assertEqual(self.request.call_count, 2)
        self.assertIn("tracing_unavailable", self.logs.getvalue())
        self.spans()

    def test_api_thread_correlates_request_and_document(self):
        with TestClient(app) as client, redirect_stdout(StringIO()) as logs, \
                patch("invoices.pipeline.ingest", return_value=[Page(TEXT, "pdf_text")]):
            result = client.post("/v1/extractions", files={"file": ("private.pdf", b"%PDF-test")})
        self.assertEqual(result.status_code, 200)
        child, root = self.spans()
        self.assertIn(result.headers["x-request-id"], str(root.attributes))
        self.assertIn(format(child.context.trace_id, "032x"), logs.getvalue())

    def test_cli_separates_documents_and_flushes_once(self):
        with TemporaryDirectory() as dest, patch.object(self.sdk, "flush", wraps=self.sdk.flush) as flush, \
                patch("invoices.pipeline.ingest", return_value=[Page(TEXT, "pdf_text")]):
            self.assertEqual(cli.main(["--output", dest, "private.pdf", "second.pdf"]), 0)
            self.assertTrue((Path(dest) / "second.json").exists())
            flush.assert_called_once()
        _, first, _, second = self.spans()
        self.assertNotEqual(first.context.trace_id, second.context.trace_id)
        key = "langfuse.observation.metadata.run_id"
        self.assertEqual(first.attributes[key], second.attributes[key])


class EnvironmentTests(TestCase):
    def test_environment_and_content_are_independent(self):
        for environment in ("local", "dev"):
            for capture in ("0", "1"):
                with self.subTest(environment=environment, capture=capture):
                    self.check_export(environment, capture)

    def check_export(self, environment, capture):
        exporter = InMemorySpanExporter()
        tracing._client.cache_clear()
        with patch.dict("os.environ", LANGFUSE_TRACING_ENVIRONMENT=environment,
                        LANGFUSE_ENABLED="1", LANGFUSE_CAPTURE_CONTENT=capture,
                        LANGFUSE_FLUSH_AT="1", LANGFUSE_PUBLIC_KEY="pk-lf-" + uuid4().hex,
                        LANGFUSE_SECRET_KEY="sk-lf-test", LANGFUSE_BASE_URL="http://localhost:3000"), \
                patch("langfuse.Langfuse", side_effect=lambda **kw: Langfuse(span_exporter=exporter, **kw)):
            sdk = tracing._client()
            try:
                with tracing.document(uuid4().hex, uuid4().hex):
                    with tracing.generation("example", "text", "1", "test-prompt", "test-input") as call:
                        call.metrics.update(prompt_tokens=8, completion_tokens=2, cost=0.001)
                        call.output = "test-output"
                tracing.flush()
                child, root = exporter.get_finished_spans()
                for span in (child, root):
                    self.assertEqual(span.attributes["langfuse.environment"], environment)
                    for field in ("test-prompt", "test-input", "test-output"):
                        self.assertEqual(field in span.to_json(), capture == "1")
                self.assertEqual(child.attributes["langfuse.observation.model.name"], "example")
                self.assertIn("langfuse.observation.usage_details", child.attributes)
                self.assertIn("langfuse.observation.cost_details", child.attributes)
            finally:
                tracing._client.cache_clear()
                sdk.shutdown()
