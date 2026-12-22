"""Offline verification policy. Routing never dispatches a provider request."""
from statistics import mean

POLICY = "hybrid-v2"
WEIGHTS = {"headers": 35, "arithmetic": 30, "line_items": 20, "ocr": 10, "completeness": 5}
ACCEPT = 95
TARGETED = 80


def score_evidence(fields, checks, coverage, ocr_confidence, missing, *, items_applicable=True):
    if ocr_confidence is not None and not 0 <= ocr_confidence <= 100:
        raise ValueError("OCR confidence must be between 0 and 100")
    headers = [v for k, v in fields.items() if not k.startswith("line_items[")]
    cells = [v for k, v in fields.items() if k.startswith("line_items[")]
    components = {
        "headers": mean(headers),
        "arithmetic": 100 * mean(v == "pass" for v in checks.values()),
        "line_items": mean(cells or [0]) if items_applicable else None,
        "ocr": ocr_confidence,
        "completeness": coverage * (1 - missing / len(fields)) if cells or not items_applicable else 0,
    }
    active = {k: v for k, v in WEIGHTS.items() if components[k] is not None}
    overall = sum(components[k] * weight for k, weight in active.items()) / sum(active.values())
    return {
        "policy": POLICY, "components": components, "weights": active,
        "fields": fields, "checks": checks, "page_coverage": coverage,
        "overall": round(overall, 6),
    }


def route(score, blockers, conflicts, *, image_available, fallback_used,
          accept=ACCEPT, targeted=TARGETED):
    """Separate the proposed escalation from the safe disposition without a fallback."""
    if not 0 <= targeted < accept <= 100:
        raise ValueError("Expected 0 <= targeted < accept <= 100")
    if conflicts:
        decision = "human_review"
    elif not blockers and score >= accept:
        decision = "accept"
    elif fallback_used or not image_available:
        decision = "human_review"
    elif score >= targeted:
        decision = "selective_vision"
    else:
        decision = "full_vision"
    return {
        "decision": decision, "blockers": sorted(set(blockers)), "conflicts": sorted(set(conflicts)),
        "thresholds": {"accept": accept, "selective_vision": targeted},
        "image_available": image_available, "fallback_used": fallback_used,
    }
