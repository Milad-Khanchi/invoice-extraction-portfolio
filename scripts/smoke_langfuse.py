"""Check Langfuse write and read access with one synthetic trace and no paid calls."""
import logging
import os
import socket
from time import sleep
from urllib.parse import urlsplit
from uuid import uuid4

from invoices import tracing


def verify(rows, trace_id):
    if len(rows) < 3:
        return False
    expected = {"invoice.extract", "openrouter.text", "openrouter.vision"}
    if len(rows) != 3 or {row.name for row in rows} != expected:
        raise SystemExit("Unexpected observations in the smoke trace.")
    root = next(row for row in rows if row.name == "invoice.extract")
    for row in rows:
        if row.trace_id != trace_id:
            raise SystemExit("Trace identity check failed.")
        if tracing.capture_content():
            expected_input = "image pages omitted" if row.name == "openrouter.vision" else "smoke-input"
            if expected_input not in str(row.input) or "smoke-output" not in str(row.output):
                raise SystemExit("Synthetic input or output missing.")
        elif row.input is not None or row.output is not None:
            raise SystemExit("Content redaction check failed.")
        if row is not root and (row.parent_observation_id != root.id or row.type != "GENERATION"):
            raise SystemExit("Generation grouping check failed.")
    return True


def main():
    logging.disable(logging.CRITICAL)
    if os.getenv("LANGFUSE_ENABLED") != "1":
        raise SystemExit("Set LANGFUSE_ENABLED=1 in .env.")
    os.environ["LANGFUSE_TRACING_ENVIRONMENT"] = "smoke"
    os.environ["LANGFUSE_SAMPLE_RATE"] = "1"
    client = tracing._client()
    if client is None:
        raise SystemExit("Check Langfuse keys and base URL in .env.")
    url = urlsplit(os.environ["LANGFUSE_BASE_URL"])
    if url.scheme != "https" and url.hostname not in ("localhost", "127.0.0.1"):
        raise SystemExit("Use HTTPS for a remote Langfuse host.")
    socket.getaddrinfo(url.hostname, url.port or 443)
    if not client.auth_check():
        raise SystemExit("Authentication failed. Check project keys and region.")
    trace_id = uuid4().hex
    print("Authenticated. Synthetic trace ID", trace_id, flush=True)
    with tracing.document(uuid4().hex, trace_id):
        for route in ("text", "vision"):
            content = "smoke-input" if route == "text" else [{}]
            with tracing.generation("synthetic", route, "smoke", "Test only", content) as call:
                call.output = "smoke-output"
    client.flush()
    for delay in (1, 2, 4, 8, 12, 15):
        sleep(delay)
        rows = client.api.observations.get_many(
            trace_id=trace_id, fields="core,basic,io", limit=10).data
        if verify(rows, trace_id):
            mode = "synthetic content" if tracing.capture_content() else "empty inputs and outputs"
            print(f"Langfuse verified both generations under one trace with {mode}.")
            return
    raise SystemExit("Trace not visible yet. Check the smoke environment and ingestion status.")


if __name__ == "__main__":
    try:
        main()
    except socket.gaierror:
        raise SystemExit("Cannot resolve Langfuse host. Check DNS and base URL.") from None
    except Exception as error:
        raise SystemExit(f"Langfuse check failed ({type(error).__name__}). Check project access and connectivity.") from None
