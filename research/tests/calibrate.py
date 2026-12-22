"""Replay the application verifier with cached development answers. No inference."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
from time import perf_counter_ns

import mlflow

from benchmark import HEADERS, cases, items, matches
from calibration_cases import controls
from invoices.extraction import Invoice, decode
from invoices.openrouter import MAX_TOKENS, PROMPT
from invoices.routing import POLICY, route
from invoices.validation import verify
from invoices.vision import targets
from track_ingestion import setup_experiment

CACHE = Path("scratch/openrouter-paid-dev")


def disposition(result):
    decision = result["routing"]["decision"]
    if decision.endswith("_vision"):
        return "vision" if targets(result) else "human_review"
    return decision


def replay():
    predictions = {}
    for name, text, data, expected in controls():
        result = verify(Invoice.model_validate(data), text, 1, ["synthetic"], image_available=True)
        predictions[name] = {"expected": expected, "actual": disposition(result)}

    counts = Counter()
    elapsed = []
    thresholds = Counter()
    models = json.loads((CACHE / "models.json").read_text())
    records = cases("dev")
    if len(set(models)) != 4 or len(models) != 4 or len(records) != 40:
        raise ValueError("Incomplete development set")
    for row in records:
        for model in models:
            key = [model, PROMPT, MAX_TOKENS, 0, row["id"], row["text"], "paid-v1"]
            name = sha256(json.dumps(key).encode()).hexdigest()
            response = json.loads((CACHE / (name + ".json")).read_text())
            counts["attempts"] += 1
            try:
                candidate = decode(response.get("answer", ""))
            except ValueError:
                counts["failed"] += 1
                continue
            start = perf_counter_ns()
            result = verify(candidate, row["text"], 1, ["dev_text"], image_available=True)
            elapsed.append((perf_counter_ns() - start) / 1e6)
            action = disposition(result)
            counts[action] += 1
            gold = row["expected"]
            exact = (all(matches(k, gold[k], result) for k in HEADERS)
                     and items(gold["line_items"]) == items(result["line_items"]))
            routing = result["routing"]
            for cutoff in (90, 95, 98):
                trial = route(result["scores"]["overall"], routing["blockers"], routing["conflicts"],
                              image_available=True, fallback_used=False, accept=cutoff)
                if trial["decision"] == "accept":
                    thresholds[f"accepted_{cutoff}"] += 1
                    thresholds[f"wrong_{cutoff}"] += int(not exact)
            if action == "accept" and not exact:
                counts["wrong_accept"] += 1
            if action != "accept" and exact:
                counts["exact_" + action] += 1
    metrics = {k: counts[k] for k in ("attempts", "failed", "accept", "wrong_accept",
                                      "vision", "exact_vision", "human_review", "exact_human_review")}
    metrics.update(thresholds)
    metrics.update(controls_unnecessary_vision=sum(v["actual"] == "vision" and v["expected"] != "vision"
                                                    for v in predictions.values()),
                   median_verify_ms=round(median(elapsed), 4),
                   controls_passed=sum(v["actual"] == v["expected"] for v in predictions.values()),
                   controls_total=len(predictions))
    return dict(policy=POLICY, metrics=metrics, controls=predictions)


if __name__ == "__main__":
    report = replay()
    _, params = setup_experiment(Path(__file__), "invoice-validator-dev-v2")
    with mlflow.start_run(run_name=POLICY) as run:
        report["run_id"] = run.info.run_id
        mlflow.log_params({k: params[k] for k in ("runner_sha256", "python", "mlflow", "git_commit", "dirty")})
        mlflow.log_param("policy", POLICY)
        mlflow.log_metrics(report["metrics"])
        mlflow.log_dict(report, "calibration.json")
    output = Path("scratch/calibration") / (POLICY + ".json")
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n")
    print(output, report["metrics"])
