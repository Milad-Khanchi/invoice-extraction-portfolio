"""Offline scoring of cached hosted trial results. No model access required."""
import argparse
from collections import Counter
from importlib.metadata import version
import json
from pathlib import Path
from statistics import median
from time import perf_counter

from benchmark import cases, score as score_review
from compare_semantic import export, score, summarize
from invoices.extraction import decode
from invoices.openrouter import MAX_TOKENS, free_id
from invoices.validation import POLICY, verify
import openrouter_inputs
import paid_inputs
from hosted_inputs import digest
from routing_metrics import add_routing
from semantic_inputs import PROMPT
from track_ingestion import RESULTS, setup_experiment


def evaluate(model, raw, sources, review, trial=openrouter_inputs, *, dev=False):
    observations, raw_scores, predictions = [], [], {}
    for case in [*raw, *review]:
        is_raw = "doc_id" in case
        source = sources[case["doc_id"]] if is_raw else case
        path = trial.cache_path(model, source, trial.DEV_ROOT) if dev else trial.cache_path(model, source)
        if not path.is_file():
            raise ValueError(f"Missing cached prediction for {model} {source['id']}")
        response = json.loads(path.read_text())
        failure = response.get("error")
        result = {}
        start = perf_counter()
        if not failure:
            try:
                invoice = decode(response["answer"])
                result = verify(invoice, source["text"], case.get("pages", 1),
                                response.get("provider") or "hosted", image_available=is_raw)
            except (ValueError, ArithmeticError):
                failure = "invalid_candidate"
        verify_ms = round((perf_counter() - start) * 1000, 3)
        elapsed = None if failure else source.get("ingest_ms", 0) + response["inference_ms"] + verify_ms
        row = {
            "id": source["id"], "text_sha256": digest(source["text"]),
            "failed": bool(failure), "error": failure, "provider": response.get("provider"),
            "served_model": response.get("served_model"),
            "finish_reason": response.get("finish_reason"),
            "usage_recorded": "input_tokens" in response and "output_tokens" in response,
            "input_tokens": response.get("input_tokens", 0),
            "output_tokens": response.get("output_tokens", 0),
            "cached_tokens": response.get("cached_tokens", 0),
            "inference_ms": response["inference_ms"],
            "elapsed_ms": elapsed, "parse_verify_ms": verify_ms,
        }
        if result:
            row.update(scores=result["scores"], routing=result["routing"])
        if trial is paid_inputs:
            row["cost_usd"] = response.get("cost_usd")
        if is_raw:
            row.update(score(case, result))
            raw_scores.append(row)
        else:
            predictions[source["id"]] = result
            if dev:
                row["unsupported_fields"] = [field for reason in result.get("review_reasons", [])
                                             if reason["code"] == "unsupported"
                                             for field in reason["fields"]]
            row.update(needs_review=result.get("needs_review"),
                       reasons=[r["code"] for r in result.get("review_reasons", [])])
        observations.append(row)

    if dev:
        return score_dev(review, predictions, observations)
    quality = summarize(raw_scores)
    quality.pop("provider_calls")
    quality.pop("api_cost_usd")
    quality.pop("schema_failures")
    usable = [r for r in raw_scores if not r["paired_format"] and not r["failed"]]
    review_report = score_review(review, predictions)
    counts = Counter(r["error"] for r in observations if r["failed"])
    metrics = {
        **{"raw_" + k: v for k, v in quality.items()},
        "valid_outputs": len(observations) - sum(counts.values()),
        "raw_valid": len(usable),
        "raw_valid_reviews": sum(r["needs_review"] for r in usable),
        "raw_valid_mandatory_reviews": sum(r["required_review"] for r in usable),
        "review_valid": sum(bool(r) for r in predictions.values()),
        "review_exact": review_report["exact_documents"],
        "review_header_accuracy": review_report["header_accuracy"],
        "review_line_f1": review_report["line_items"]["f1"],
        **{"review_" + k: v for k, v in review_report["review"].items()},
        "provider_calls": len(observations) - counts["skipped_throttled"],
        "api_cost_usd": 0, "rate_limited": counts["http_429"],
        "usage_records": sum(r["usage_recorded"] for r in observations),
        "incomplete": counts["incomplete_output"],
        "skipped": counts["skipped_throttled"],
        "review_false_accepts": sum(predictions[k].get("needs_review") is False
                                    for k in review_report["errors"]),
        "failed": sum(counts.values()), "invalid_candidates": counts["invalid_candidate"],
        "input_tokens": sum(r["input_tokens"] for r in observations),
        "output_tokens": sum(r["output_tokens"] for r in observations),
    }
    if trial is paid_inputs:
        del metrics["api_cost_usd"]
        add_costs(metrics, observations)
    if usable:
        measured = summarize(usable)
        metrics.update(valid_header_accuracy=measured["headers_correct"] / measured["headers_expected"],
                       valid_line_f1=measured["line_f1"], valid_exact_rate=measured["exact"] / len(usable))
    return metrics, {"observations": observations, "review": review_report}


def add_costs(metrics, observations):
    costs = [r["cost_usd"] for r in observations if r["cost_usd"] is not None]
    metrics["cost_records"] = len(costs)
    metrics["reported_cost_usd"] = round(sum(costs), 10)
    if len(costs) == len(observations):
        metrics["api_cost_usd"] = metrics["reported_cost_usd"]
        metrics["mean_cost_usd"] = metrics["api_cost_usd"] / len(costs)


def score_dev(records, predictions, observations):
    report = score_review(records, predictions)
    accepted = {k for k, v in predictions.items() if v.get("needs_review") is False}
    errors = set(report["errors"])
    reviewed = {k for k, v in predictions.items() if v.get("needs_review") is True}
    times = [r["elapsed_ms"] for r in observations if r["elapsed_ms"] is not None]
    metrics = {
        "documents": len(records), "exact": report["exact_documents"],
        "header_accuracy": report["header_accuracy"], "line_f1": report["line_items"]["f1"],
        "auto_accepted": len(accepted), "false_accepts": len(accepted & errors),
        "correct_accepts": len(accepted - errors),
        "reviews": len(reviewed), "exact_but_reviewed": len(reviewed - errors),
        "failed": sum(r["failed"] for r in observations),
        "provider_calls": len(observations), "timed_documents": len(times),
        "input_tokens": sum(r["input_tokens"] for r in observations),
        "output_tokens": sum(r["output_tokens"] for r in observations),
    }
    if times:
        metrics["median_ms"] = median(times)
    add_costs(metrics, observations)
    if metrics["correct_accepts"] and "api_cost_usd" in metrics:
        metrics["api_usd_per_correct_accept"] = metrics["api_cost_usd"] / metrics["correct_accepts"]
    return metrics, {"observations": observations, "dev": report}


def main():
    import mlflow

    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--paid", action="store_true")
    mode.add_argument("--paid-dev", action="store_true")
    args = parser.parse_args()
    args.paid = args.paid or args.paid_dev
    trial = paid_inputs if args.paid else openrouter_inputs
    root = trial.DEV_ROOT if args.paid_dev else trial.ROOT
    provider = "openrouter"
    if args.paid:
        provider = "paid-dev" if args.paid_dev else "paid"
    if not (root / "models.json").exists():
        raise SystemExit(f"Run make {provider}-inputs first")
    models = json.loads((root / "models.json").read_text())
    if args.paid:
        if not models or models != [m for m in paid_inputs.PAID_MODELS if m in models]:
            raise SystemExit("Unexpected paid model selection")
    elif models != json.loads((root / "plan.json").read_text()) or not all(map(free_id, models)):
        raise SystemExit("Incomplete OpenRouter trial")
    raw, params = setup_experiment(__file__, "invoice-semantic-dev-v1")
    if args.paid_dev:
        raw, sources, review = [], {}, cases("dev")
    else:
        sources = {r["id"]: r for r in json.loads((root / "inputs.json").read_text())}
        if any(sources[c["doc_id"]]["sha256"] != c["sha256"] for c in raw):
            raise SystemExit("Stale source transcripts")
        review = cases("review")
    files = sorted(Path("research/src/invoices").glob("*.py"))
    files.extend(Path(__file__).with_name(f) for f in
                 ["benchmark.py", "routing_metrics.py", "compare_semantic.py", "hosted_inputs.py", Path(trial.__file__).name, "semantic_inputs.py"])
    params.update(repeats=1, concurrency=1, temperature=0, max_tokens=MAX_TOKENS,
                  prompt_sha256=digest(PROMPT), review_sha256=digest(json.dumps(review)),
                  source_sha256=digest("".join(p.read_text() for p in files)),
                  pydantic=version("pydantic"), policy=POLICY, psm=6)
    run_name = "openrouter-free"
    if args.paid:
        run_name = "openrouter-paid-dev" if args.paid_dev else "openrouter-paid"
        if args.paid_dev:
            params["dev_sha256"] = params.pop("review_sha256")
            params.update(split="hyperbots-dev", psm="not applicable")
        params.update(concurrency=len(models), pricing_per_token=(root / "prices.json").read_text())
    with mlflow.start_run(run_name=run_name) as parent:
        folder = RESULTS / "runs" / parent.info.run_id
        folder.mkdir(parents=True)
        mlflow.log_params(params)
        summary = {"parent": parent.info.run_id, "params": params, "models": {}}
        for index, model in enumerate(models, 1):
            with mlflow.start_run(run_name=model, nested=True) as child:
                metrics, report = evaluate(model, raw, sources, review, trial, dev=args.paid_dev)
                add_routing(metrics, report)
                mlflow.log_param("model", model)
                mlflow.log_metrics(metrics)
                name = f"model-{index}"
                export(folder, name, dict(model=model, **report))
                summary["models"][model] = dict(run=child.info.run_id, artifact=name, metrics=metrics)
                keys = ("exact", "line_f1", "false_accepts", "failed") if args.paid_dev else (
                    "raw_exact", "raw_line_f1", "raw_false_accepts", "review_exact", "failed")
                print(model, {k: metrics[k] for k in keys})
        export(folder, "summary", summary)
        print(folder)


if __name__ == "__main__":
    main()
