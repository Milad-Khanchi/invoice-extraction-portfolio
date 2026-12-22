"""Coordinate one extraction without coupling it to the CLI or HTTP."""
from collections.abc import Callable
from pathlib import Path
from statistics import mean
from subprocess import SubprocessError

from PIL import Image

from .extraction import Invoice, decode
from .ingestion import ingest
from .provider import ProviderError
from .validation import verify
from .vision import MAX_PAGES, render, repair, targets


def extract(source: Path, generate: Callable[[str], str], *,
            vision: Callable[[list[bytes]], str] | None = None,
            on_verified: Callable[[dict], None] | None = None) -> dict:
    pages = ingest(source)
    text = "\f".join(page.text for page in pages)
    if not text.strip() or len(text) > 100_000:
        raise ValueError("No usable text or document exceeds text budget")
    invoice = decode(generate(text))
    confidence = [score for page in pages for score in page.confidences]
    available = vision is not None and len(pages) <= MAX_PAGES

    def evaluate(candidate: Invoice, used=False) -> dict:
        # Only local page text can support a prediction, including after repair.
        checked = verify(candidate, text, len(pages), [page.method for page in pages],
                         ocr_confidence=mean(confidence) if confidence else None,
                         image_available=available, fallback_used=used)
        if on_verified is not None:
            on_verified(checked)
        return checked

    before = evaluate(invoice)
    route = before["routing"]
    if route["decision"] not in {"selective_vision", "full_vision"}:
        if vision is not None and not available and before["needs_review"]:
            route["fallback_status"] = "page_limit"
        return before

    fields = targets(before)
    initial = {"initial_decision": route["decision"], "initial_score": before["scores"]["overall"],
               "initial_blockers": route["blockers"], "target_fields": fields}

    def review(reason: str, used: bool) -> dict:
        route.update(initial, decision="human_review", fallback_used=used, fallback_status=reason)
        return before

    if not fields or vision is None:
        return review("no_repairable_fields", False)
    try:
        images = render(source, len(pages))
    except (OSError, ValueError, SubprocessError, Image.DecompressionBombError):
        # A failed optional render must preserve the usable text result.
        return review("render_failed", False)
    try:
        answer = vision(images)
    except ProviderError as error:
        return review(str(error), True)
    except (OSError, RecursionError):
        return review("vision_unavailable", True)
    try:
        after = evaluate(repair(invoice, before, answer), used=True)
    except (ValueError, ArithmeticError, RecursionError):
        return review("invalid_or_unsafe_patch", True)
    if after["scores"]["overall"] < initial["initial_score"]:
        return review("score_regression", True)
    after["routing"].update(initial, fallback_status="revalidated")
    return after
