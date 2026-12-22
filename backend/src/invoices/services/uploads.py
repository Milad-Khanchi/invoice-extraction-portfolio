"""Claim an upload before paid work and persist its result and attempt history together."""
from collections.abc import Callable
from dataclasses import dataclass, replace
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from time import perf_counter

from sqlalchemy.exc import SQLAlchemyError

from .originals import metadata
from ..persistence import objects
from ..persistence.models import InvoiceRecord
from ..persistence.repository import InvoiceRepository, Replay, Snapshot, UploadConflict
from ..pipeline import extract
from ..provider import ProviderError

ENGINE_VERSION = "invoice-pipeline-v1"


@dataclass(frozen=True)
class SavedUpload:
    invoice: InvoiceRecord
    replayed: bool


class AttemptRecorder:
    """One recorder per document. Retain metrics and scores only, never raw responses."""

    def __init__(self, model: str):
        self.model = model
        self.attempts: list[Snapshot] = []

    def call(self, route: str, fn: Callable, content) -> str:
        start = perf_counter()
        usage = {}
        try:
            answer, usage = fn(content)
            return answer
        except ProviderError as exc:
            usage = exc.usage
            raise
        finally:
            elapsed = round((perf_counter() - start) * 1000)
            cost = usage.get("cost")
            self.attempts.append(Snapshot(
                route=route, model=self.model, engine_version=ENGINE_VERSION,
                duration_ms=usage.get("inference_ms", elapsed), outcome="failed", scores_json=None,
                input_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"),
                cost=Decimal(str(cost)) if cost is not None else None,
            ))

    def verified(self, result: dict):
        self.attempts[-1] = replace(
            self.attempts[-1], scores_json=result["scores"],
            outcome=result["routing"]["decision"],
            reason_codes=tuple(r["code"] for r in result["review_reasons"]),
        )

    def finish(self, result: dict) -> list[Snapshot]:
        route = result["routing"]
        status = route.get("fallback_status")
        if status and status != "revalidated":
            last = self.attempts[-1]
            outcome = "rejected" if status in {"score_regression", "invalid_or_unsafe_patch"} else "failed"
            self.attempts[-1] = replace(
                last, outcome=outcome if route["fallback_used"] else "human_review",
                reason_codes=(*last.reason_codes, status),
            )
        return self.attempts


def save_upload(path: Path, repository: InvoiceRepository, idempotency_key: str,
                model: str, generate: Callable, vision: Callable | None, log: Callable,
                *, filename: str) -> SavedUpload:
    """The input is the private temporary file already checked by the upload adapter."""
    data = path.read_bytes()
    digest = sha256(data).digest()
    claim = repository.claim(idempotency_key, digest)
    replayed = isinstance(claim, Replay)
    if replayed:
        invoice_id = claim.invoice_id
    else:
        recorder = AttemptRecorder(model)
        tenant = repository.scope.tenant_id
        written = False
        try:
            original = metadata(filename, data[:8], len(data), digest)
            store = objects.object_store()
            generation = store.put(tenant, original.object_id, data)
            written = True
            del data
            result = extract(
                path, lambda text: recorder.call("text", generate, text),
                vision=(lambda images: recorder.call("vision", vision, images)) if vision else None,
                on_verified=recorder.verified,
            )
            invoice_id = repository.complete(claim, result, recorder.finish(result), original=original)
        except Exception:
            # Never release a newer owner's lease or mask the original failure.
            try:
                repository.fail(claim)
                if written:
                    store.delete(tenant, original.object_id, generation=generation)
            except objects.StorageError:
                log("original_cleanup_failed")
            except (SQLAlchemyError, UploadConflict, PermissionError):
                log("claim_release_failed")
            raise
    invoice = repository.get(invoice_id)
    if invoice is None:
        raise RuntimeError("Saved invoice unavailable")
    log("invoice_replayed" if replayed else "invoice_saved", invoice_id=str(invoice_id))
    return SavedUpload(invoice, replayed)
