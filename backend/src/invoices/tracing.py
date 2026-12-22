"""Opt-in Langfuse observations. Content capture is a separate, explicit choice."""
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import lru_cache
import json
import os
import re
import sys
from time import perf_counter
from uuid import uuid4

from .provider import ProviderError


@dataclass
class Call:
    metrics: dict = field(default_factory=dict)
    output: str | None = None


def capture_content():
    return os.getenv("LANGFUSE_CAPTURE_CONTENT") == "1"


@dataclass
class Document:
    run_id: str
    document_id: str
    root: object | None = None
    attempts: int = 0


_current: ContextVar[Document | None] = ContextVar("invoice_trace", default=None)


def _warning(stage: str):
    with suppress(OSError, ValueError):
        print(json.dumps({"severity": "warning", "event": "tracing_unavailable", "stage": stage}),
              file=sys.stderr, flush=True)


@lru_cache(maxsize=1)
def _client():
    if not all(os.getenv(k, "").strip() for k in (
            "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL")):
        _warning("configuration")
        return None
    from langfuse import Langfuse
    from opentelemetry.sdk.trace import TracerProvider

    # Keep other libraries' spans out of the invoice exporter.
    return Langfuse(tracer_provider=TracerProvider(), timeout=3)


def _end(span):
    if span is not None:
        try:
            span.end()
        except Exception:
            _warning("end")


@contextmanager
def document(run_id: str, document_id: str):
    state = Document(run_id, document_id)
    token = _current.set(state)
    try:
        yield
    finally:
        _current.reset(token)
        _end(state.root)


def _start(state, model, route, version, messages):
    if state.root is None:
        client = _client()
        if client is None:
            return None
        state.root = client.start_observation(
            name="invoice.extract", input=messages, trace_context={"trace_id": state.document_id},
            metadata={"run_id": state.run_id, "document_id": state.document_id},
        )
    state.attempts += 1
    return state.root.start_observation(
        name="openrouter." + route, as_type="generation", model=model, version=version, input=messages,
        metadata={"route": route, "attempt": state.attempts},
    )


def _reason(error):
    if isinstance(error, ProviderError):
        code = str(error)
        if code in {"incomplete_output", "malformed_response", "timeout", "dns_failure",
                    "provider_error", "certificate_verification_failed"} or re.fullmatch(
                        r"http_[1-5][0-9]{2}", code):
            return code
    return "request_failed"


@contextmanager
def generation(model: str, route: str, version: str, prompt: str, content: str | list):
    """Keep captured content separate from usage returned to the logger and database."""
    call = Call()
    if os.getenv("LANGFUSE_ENABLED") != "1":
        yield call
        return
    state = _current.get()
    standalone = state is None
    if standalone:
        state = Document(uuid4().hex, uuid4().hex)
    capture = capture_content()
    try:
        messages = None
        if capture:
            user = content if isinstance(content, str) else f"[{len(content)} image pages omitted]"
            messages = [{"role": "system", "content": prompt}, {"role": "user", "content": user}]
        span = _start(state, model, route, version, messages)
    except Exception:
        _warning("start")
        span = None
    started = perf_counter()
    reason = None
    try:
        yield call
    except Exception as exc:
        reason = _reason(exc)
        raise
    finally:
        if span is not None:
            try:
                _record(span, call.metrics, started, reason)
                if capture and not reason and call.output is not None:
                    span.update(output=call.output)
                    state.root.update(output=call.output)
            except Exception:
                _warning("update")
            finally:
                _end(span)
        if standalone:
            _end(state.root)


def _record(span, metrics, started, reason):
    usage = {target: metrics[key] for key, target in (
        ("prompt_tokens", "input"), ("completion_tokens", "output"))
        if type(metrics.get(key)) is int and metrics[key] >= 0}
    cost = metrics.get("cost")
    known = type(cost) in (int, float) and 0 <= cost < float("inf")
    span.update(
        metadata={"outcome": "failed" if reason else "success",
                  "latency_ms": round((perf_counter() - started) * 1000)},
        level="ERROR" if reason else "DEFAULT", status_message=reason,
        usage_details=usage or None, cost_details={"total": cost} if known else None,
    )


def flush():
    if _client.cache_info().currsize:
        try:
            client = _client()
            if client is not None:
                client.flush()
        except Exception:
            _warning("flush")
