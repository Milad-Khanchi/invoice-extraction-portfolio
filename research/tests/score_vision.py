"""Replay the same vision calls under alternative routing policies. Never dispatch a request."""
import json
import re
from pathlib import Path

from compare_semantic import digest, export, score, summarize
from invoices.extraction import Invoice, decode, parse_object
from invoices.validation import POLICY, verify
from track_ingestion import RESULTS, setup_experiment
from vision_inputs import MODELS, ROOT, baseline, cache_path, inputs, targets

STRATEGIES = ("text", "direct", "full_fallback", "crop_fallback", "hybrid")


def choose(strategy, decision):
    if strategy == "direct":
        return "full"
    if strategy == "text" or decision not in {"selective_vision", "full_vision"}:
        return None
    if strategy == "hybrid":
        return "crop" if decision == "selective_vision" else "full"
    return {"crop_fallback": "crop", "full_fallback": "full"}[strategy]


def same_line(original, replacement):
    def description(item):
        # Preserve numbers, word boundaries, decimal commas and product punctuation.
        return " ".join(re.sub(r",(?=\s)", "", item.description or "").casefold().split())

    return (description(original) == description(replacement)
            and original.quantity == replacement.quantity
            and original.unit_price == replacement.unit_price
            and original.total == replacement.total)


def normalize_grouping(patch):
    def normalize(record, keys):
        for key in keys:
            value = record.get(key)
            if isinstance(value, str) and re.fullmatch(r"-?\d{1,3}(?:,\d{3})+\.\d{2}", value):
                record[key] = value.replace(",", "")

    normalize(patch, ("subtotal", "tax_amount", "total_amount"))
    if isinstance(patch.get("line_items"), list):
        for item in patch["line_items"]:
            if isinstance(item, dict):
                normalize(item, ("unit_price", "total"))


def merge(candidate, before, job, answer):
    fields = set(targets(before))
    if job["variant"] == "full":
        patch = decode(answer).model_dump(include=fields)
    else:
        patch = parse_object(answer)
        normalize_grouping(patch)
        if set(patch) != fields or fields != set(job["fields"]):
            raise ValueError("Unexpected patch fields")
    merged = Invoice.model_validate({**candidate.model_dump(), **patch})
    if "line_items" in fields:
        # Keep every fully supported, reconciled line, including duplicate occurrences.
        remaining = merged.line_items.copy()
        for i, item in enumerate(candidate.line_items):
            supported = all(before["scores"]["fields"][f"line_items[{i}].{k}"] == 100
                            for k in item.model_dump())
            if supported and before["scores"]["checks"][f"row_{i}_mismatch"] == "pass":
                match = next((i for i, row in enumerate(remaining) if same_line(item, row)), None)
                if match is None:
                    raise ValueError("Patch changed a verified line")
                remaining.pop(match)
    return merged


def replay(case, row, model, strategy, jobs):
    cached, candidate, before = baseline(model, row, case["pages"])
    decision = before["routing"]["decision"]
    variant = choose(strategy, decision)
    direct = strategy == "direct"
    calls = [] if direct else [cached]
    result, error, preparation = before, None, 0
    if variant:
        job = jobs[model, row["id"], variant]
        if job["route"] != decision:
            raise ValueError("Stale routing plan")
        response = json.loads(cache_path(job).read_text())
        calls.append(response)
        preparation = job["prepare_ms"]
        try:
            if response.get("error"):
                raise ValueError("Incomplete output")
            updated = (decode(response["answer"]) if direct else
                       merge(candidate, before, job, response["answer"]))
            # Model output is never treated as independent evidence.
            result = verify(updated, row["text"], case["pages"], "source_text",
                            image_available=True, fallback_used=True)
        except (ValueError, ArithmeticError):
            result = {} if direct else before
            error = response.get("error") or "invalid_or_unsafe_patch"
    observation = score(case, result)
    costs = [r.get("cost_usd") for r in calls]
    observation.update(
        failed=bool(error), error=error, initial_route=decision, vision=variant,
        initial_score=before["scores"]["overall"], preparation_ms=preparation,
        elapsed_ms=row["ingest_ms"] + preparation + sum(r["inference_ms"] for r in calls),
        provider_calls=len(calls), input_tokens=sum(r["input_tokens"] for r in calls),
        output_tokens=sum(r["output_tokens"] for r in calls),
        cost_usd=sum(costs) if None not in costs else None,
        checks=result.get("scores", {}).get("checks", {}),
    )
    return observation


def metrics_for(records):
    metrics = summarize(records)
    primary = [r for r in records if not r["paired_format"]]
    metrics.update(provider_calls=sum(r["provider_calls"] for r in primary),
                   vision_calls=sum(bool(r["vision"]) for r in primary),
                   crop_calls=sum(r["vision"] == "crop" for r in primary),
                   total_ms=sum(r["elapsed_ms"] for r in primary))
    metrics["rejected_updates"] = sum(r["error"] == "invalid_or_unsafe_patch" and
                                      r["provider_calls"] == 2 for r in primary)
    del metrics["api_cost_usd"]
    if all(r["cost_usd"] is not None for r in primary):
        metrics["api_cost_usd"] = sum(r["cost_usd"] for r in primary)
    return metrics


def main():
    import mlflow

    if not (ROOT / "jobs.json").exists():
        raise SystemExit("Run make prepare-vision and make vision-inputs first")
    plan = json.loads((ROOT / "jobs.json").read_text())
    jobs = {(j["model"], j["id"], j["variant"]): j for j in plan}
    sources = {row["id"]: row for row, _, _ in inputs()}
    ledger = []
    for job in plan:
        if not cache_path(job).exists():
            raise SystemExit("Missing responses. Resume make vision-inputs")
        response = json.loads(cache_path(job).read_text())
        public = {k: v for k, v in job.items() if k not in {"prompt", "files"}}
        ledger.append({**public, "prompt_sha256": digest(job["prompt"].encode()),
                       **{k: v for k, v in response.items() if k != "answer"}})
    cases, params = setup_experiment(__file__, "invoice-vision-dev-v1")
    files = sorted(Path("research/src/invoices").glob("*.py"))
    files.extend(Path(__file__).with_name(name) for name in (
        "vision_inputs.py", "semantic_inputs.py", "compare_semantic.py", "benchmark.py", "paid_inputs.py"))
    params.update(repeats=1, policy=POLICY, concurrency=2, max_image_side=2000, merge_policy="normalized-v2",
                  plan_sha256=digest(json.dumps(plan).encode()),
                  source_sha256=digest(b"".join(p.read_bytes() for p in files)))
    with mlflow.start_run(run_name="vision-replay") as parent:
        folder = RESULTS / "runs" / parent.info.run_id
        folder.mkdir(parents=True)
        mlflow.log_params(params)
        summary = {"parent": parent.info.run_id, "params": params, "strategies": {}}
        export(folder, "vision-calls", ledger)
        for model in MODELS:
            for strategy in STRATEGIES:
                name = model.split("/")[-1] + "-" + strategy
                with mlflow.start_run(run_name=name, nested=True) as child:
                    records = [replay(c, sources[c["doc_id"]], model, strategy, jobs) for c in cases]
                    metrics = metrics_for(records)
                    mlflow.log_params({"model": model, "strategy": strategy})
                    mlflow.log_metrics(metrics)
                    export(folder, name, records)
                    summary["strategies"][name] = dict(run=child.info.run_id, metrics=metrics)
                    print(name, {k: metrics.get(k) for k in ("exact", "auto_accepted", "false_accepts",
                                                            "vision_calls", "api_cost_usd", "schema_failures")})
        export(folder, "summary", summary)
        print(folder)


if __name__ == "__main__":
    main()
