"""Batch extraction with atomic output and metadata-only events."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from time import perf_counter
from uuid import uuid4

from . import tracing
from .openrouter import MODELS, complete, complete_vision
from .pipeline import extract
from .provider import ProviderError


def write_result(target: Path, result: dict) -> None:
    with NamedTemporaryFile(dir=target.parent, delete=False, mode="w", encoding="utf-8") as stream:
        temp = Path(stream.name)
        try:
            json.dump(result, stream, indent=2, ensure_ascii=False, allow_nan=False)
            stream.write("\n")
            stream.close()
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)


def event(context, name, **fields):
    print(json.dumps({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "severity": "error" if name == "failed" else "info",
        "service": "invoice-cli", "version": "0.1.0", "event": name,
        **context, **fields,
    }), file=sys.stderr, flush=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, default=Path("outputs"))
    parser.add_argument("--model", choices=MODELS, default=MODELS[0])
    parser.add_argument("--vision", action="store_true",
                        help="Allow one paid full-page image request for recoverable gaps")
    args = parser.parse_args(argv)
    targets = [args.output / (path.stem + ".json") for path in args.inputs]
    if len({p.name.casefold() for p in targets}) != len(targets):
        parser.error("Input stems must be unique")
    if {p.resolve() for p in targets}.intersection(p.resolve() for p in args.inputs):
        parser.error("Output would overwrite an input")
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key:
        parser.error("Set OPENROUTER_API_KEY")
    try:
        args.output.mkdir(parents=True, exist_ok=True)
    except OSError:
        parser.error("Cannot create output directory")

    run_id = uuid4().hex
    failed = False
    for index, (source, target) in enumerate(zip(args.inputs, targets), 1):
        context = dict(run_id=run_id, document_id=uuid4().hex, index=index, model=args.model)
        start = perf_counter()
        event(context, "started")

        def generate(text):
            answer, usage = complete(text, args.model, key)
            event(context, "text_completion", **usage)
            return answer

        def vision(images):
            event(context, "vision_started", pages=len(images))
            answer, usage = complete_vision(images, args.model, key)
            event(context, "vision_completion", **usage)
            return answer

        try:
            with tracing.document(run_id, context["document_id"]):
                result = extract(source, generate, vision=vision if args.vision else None)
            route = result["routing"]
            if "fallback_status" in route:
                event(context, "vision_outcome", status=route["fallback_status"],
                      initial_decision=route.get("initial_decision"),
                      initial_score=route.get("initial_score"), final_score=result["scores"]["overall"])
            write_result(target, result)
        except Exception as error:
            # Isolate failures per document. Library messages can contain invoice text.
            failed = True
            code = str(error) if isinstance(error, ProviderError) else type(error).__name__
            event(context, "failed", reason=code, duration_ms=round((perf_counter() - start) * 1000))
            continue
        event(context, "completed", decision=result["routing"]["decision"],
              reasons=[r["code"] for r in result["review_reasons"]],
              duration_ms=round((perf_counter() - start) * 1000))
    tracing.flush()
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
