"""Compare proposed routes on saved evidence. Never invoke a provider."""
from collections import Counter

from invoices.routing import ACCEPT, TARGETED, route


def sweep(observations, errors):
    """Keep raw, paired and text-only inputs separate. Count failures as unresolved."""
    rows = []
    for accept, targeted in [(90, 80), (ACCEPT, TARGETED), (98, 80), (95, 70), (95, 85)]:
        counts = Counter()
        for row in observations:
            if row["failed"]:
                counts["failed"] += 1
                continue
            policy = row["routing"]
            selected = route(row["scores"]["overall"], policy["blockers"], policy["conflicts"],
                             image_available=policy["image_available"], fallback_used=policy["fallback_used"],
                             accept=accept, targeted=targeted)["decision"]
            counts[selected] += 1
            if selected == "accept" and row["id"] in errors:
                counts["false_accepts"] += 1
        rows.append({"accept_at": accept, "targeted_at": targeted, **{
            k: counts[k] for k in ("accept", "selective_vision", "full_vision", "human_review",
                                   "failed", "false_accepts")}})
    return rows


def add_routing(metrics, report):
    observations = report["observations"]
    errors = set(report.get("dev", report.get("review", {})).get("errors", {}))
    errors.update(r["id"] for r in observations if "exact" in r and
                  (not r["exact"] or r["required_review"]))
    groups = {"dev": observations} if "dev" in report else {
        "raw": [r for r in observations if r.get("paired_format") is False],
        "paired": [r for r in observations if r.get("paired_format") is True],
        "review": [r for r in observations if "paired_format" not in r],
    }
    report["threshold_sweep"] = {}
    for name, rows in groups.items():
        results = sweep(rows, errors)
        report["threshold_sweep"][name] = results
        for key in ("accept", "selective_vision", "full_vision", "human_review", "failed", "false_accepts"):
            metrics[f"{name}_route_{key}"] = results[1][key]
