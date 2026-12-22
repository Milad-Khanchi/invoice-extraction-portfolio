"""Score cached text model outputs. Only aggregate metrics and redacted observations go to MLflow."""
from collections import Counter
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
from statistics import median
from time import perf_counter

from benchmark import HEADERS, matches, normalize
from invoices.extraction import decode
from invoices.validation import POLICY, verify
from semantic_inputs import MODEL, PROMPT, REVISION
from track_ingestion import RESULTS, setup_experiment

FOLDER = Path("scratch/semantic")


def score(case, result):
    expected = case["expected"]
    aliases = {"tax_amount": "tax", "total_amount": "total"}
    errors = [k for k in HEADERS if not matches(k, expected[aliases.get(k, k)], result)]
    gold = Counter((normalize("description", r["description"]), normalize("total", r["amount"]))
                   for r in expected["lines"])
    rows = result.get("line_items", [])
    predicted = Counter((normalize("description", r["description"]), normalize("total", r["total"]))
                        for r in rows if r["description"] and r["total"] is not None)
    correct = sum((gold & predicted).values())
    exact = not errors and correct == len(rows) == len(expected["lines"])
    review = result.get("needs_review", True)
    return {
        "id": case["doc_id"], "paired_format": "derived_from" in case,
        "header_errors": errors, "rows_correct": correct, "rows_predicted": len(rows),
        "rows_expected": len(expected["lines"]), "exact": exact, "needs_review": review,
        "required_review": expected["should_flag"],
        "false_accept": not review and (not exact or expected["should_flag"]),
        "reasons": [r["code"] for r in result.get("review_reasons", [])],
        "coverage": result.get("scores", {}).get("overall", 0),
    }


def summarize(records):
    rows = [r for r in records if not r["paired_format"]]

    def total(key):
        return sum(r[key] for r in rows)

    metrics = {
        "paired_documents": len(records) - len(rows),
        "paired_false_accepts": sum(r["false_accept"] for r in records if r["paired_format"]),
        "documents": len(rows), "schema_failures": total("failed"),
        "headers_correct": sum(len(HEADERS) - len(r["header_errors"]) for r in rows),
        "headers_expected": len(HEADERS) * len(rows),
        "rows_correct": total("rows_correct"), "rows_predicted": total("rows_predicted"),
        "rows_expected": total("rows_expected"),
        "line_f1": 2 * total("rows_correct") / (total("rows_expected") + total("rows_predicted")),
        "exact": total("exact"), "reviews": total("needs_review"),
        "auto_accepted": len(rows) - total("needs_review"), "false_accepts": total("false_accept"),
        "required_reviews": total("required_review"),
        "missed_reviews": sum(r["required_review"] and not r["needs_review"] for r in rows),
        "clean_reviews": sum(not r["required_review"] and r["needs_review"] for r in rows),

        "input_tokens": total("input_tokens"), "output_tokens": total("output_tokens"),
        "api_cost_usd": 0, "provider_calls": 0,
    }
    times = [r["elapsed_ms"] for r in rows if r["elapsed_ms"] is not None]
    metrics["timed_documents"] = len(times)
    if times:
        metrics["median_ms"] = median(times)
    metrics.update({f"{k}_correct": sum(k not in r["header_errors"] for r in rows) for k in HEADERS})
    return metrics


def digest(data):
    return hashlib.sha256(data).hexdigest()


def observe(case, source, flow, output):
    row = json.loads((FOLDER / f"{source['flow']}-{case['doc_id']}.json").read_text())
    if (any(row[k] != v for k, v in source.items()) or row["model"] != MODEL or
            row["revision"] != REVISION or
            row["prompt_sha256"] != digest(PROMPT.encode())):
        raise ValueError(f"Stale generation for {flow} {case['doc_id']}")
    start = perf_counter()
    try:
        candidate = decode(row["answer"])
        result = verify(candidate, row["text"], case["pages"], flow, image_available=True)
    except (ValueError, ArithmeticError) as error:
        print(flow, case["doc_id"], type(error).__name__, flush=True)
        result = {}
    parse_ms = round((perf_counter() - start) * 1000, 3)
    if result:
        path = output / f"{flow}-{case['doc_id']}.json"
        path.write_text(json.dumps(result, indent=2) + "\n")
    observation = score(case, result)
    observation.update({k: row.get(k, 0) for k in
                        ("ingest_ms", "inference_ms", "input_tokens", "output_tokens", "peak_gb")})
    observation.update(failed=not result, parse_verify_ms=parse_ms,
                       elapsed_ms=row["ingest_ms"] + row.get("inference_ms", 0) + parse_ms,
                       text_sha256=digest(row["text"].encode()))
    params = {k: row[k] for k in ("setup_ms", "load_ms", "model", "revision", "mlx_lm",
                                   "prompt_sha256") if k in row}
    return observation, params


def export(folder, name, data):
    import mlflow

    path = folder / f"{name}.json"
    path.write_text(json.dumps(data, indent=2) + "\n")
    mlflow.log_artifact(str(path))


def main():
    import mlflow

    cases, params = setup_experiment(__file__, "invoice-semantic-dev-v1")
    files = sorted(Path("research/src/invoices").glob("*.py"))
    files.extend(Path("research/tests") / name for name in
                 ("semantic_inputs.py", "benchmark.py"))
    params.update(repeats=1, temperature=0, max_tokens=4096, concurrency=1, policy=POLICY, pydantic=version("pydantic"),
                  source_sha256=digest(b"".join(p.read_bytes() for p in files)))
    inputs = json.loads((FOLDER / "inputs.json").read_text())
    sources = {(r["flow"], r["id"]): r for r in inputs}
    flow = "psm-6-llm"
    with mlflow.start_run(run_name=flow) as run:
        folder = RESULTS / "runs" / run.info.run_id
        output = folder / "predictions"
        output.mkdir(parents=True)
        records = []
        model_params = None
        for case in cases:
            source = sources["psm-6", case["doc_id"]]
            if source["sha256"] != case["sha256"]:
                raise ValueError(f"Wrong input for {case['doc_id']}")
            record, settings = observe(case, source, flow, output)
            if model_params is not None and settings != model_params:
                raise ValueError("Inconsistent model settings")
            model_params = settings
            records.append(record)
        metrics = summarize(records)
        params.update(model_params)
        mlflow.log_params(params)
        mlflow.log_metrics(metrics)
        export(folder, flow, records)
        export(folder, "summary", dict(run=run.info.run_id, params=params, metrics=metrics))
        print(flow, metrics, flush=True)
        print(folder)


if __name__ == "__main__":
    main()
