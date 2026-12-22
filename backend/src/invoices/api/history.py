"""Tenant-scoped invoice reads. Keep full document data out of the list response."""
from datetime import date, datetime
from subprocess import SubprocessError
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from PIL import Image

from ..persistence import objects
from ..persistence.repository import InvoiceRepository
from ..services.originals import preview as render_preview
from .auth import current_repository
from .service import Failure

router = APIRouter(prefix="/v1/invoices", tags=["Invoices"])


@router.get("")
def history(status: str | None = None, cursor: str | None = None, limit: int = 25,
            q: str = Query("", max_length=150), from_date: date | None = None,
            to_date: date | None = None, repository: InvoiceRepository = Depends(current_repository)):
    before = None
    try:
        if cursor:
            stamp, identifier = cursor.split("|")
            before = datetime.fromisoformat(stamp), UUID(identifier)
            if before[0].tzinfo is None:
                raise ValueError
        rows = repository.summaries(status=status, before=before, limit=limit, q=q,
                                    from_date=from_date, to_date=to_date)
    except ValueError:
        raise Failure(400, "invalid_page", "Check dates, status, cursor and page size.") from None
    next_cursor = None
    if len(rows) == limit:
        last = rows[-1]
        next_cursor = f"{last['created_at'].isoformat()}|{last['invoice_id']}"
    return {"items": rows, "next_cursor": next_cursor}


@router.get("/{invoice_id}")
def detail(invoice_id: UUID, repository: InvoiceRepository = Depends(current_repository)):
    record = repository.get(invoice_id)
    if record is None:
        raise Failure(404, "not_found", "Invoice not found.")
    attempts = [{
        "attempt_no": item.attempt_no, "route": item.route, "outcome": item.outcome,
        "model": item.model, "engine_version": item.engine_version, "duration_ms": item.duration_ms,
        "input_tokens": item.input_tokens, "output_tokens": item.output_tokens,
        "cost": str(item.cost) if item.cost is not None else None, "currency": item.currency,
        "scores": item.scores_json, "reason_codes": item.reason_codes,
    } for item in repository.attempts(invoice_id)]
    file = repository.original(invoice_id)
    original = None if file is None else {
        "filename": file.filename, "media_type": file.media_type, "size_bytes": file.size_bytes,
    }
    return {"original": original, "invoice_id": record.invoice_id, "created_at": record.created_at,
            "updated_at": record.updated_at, "status": record.status,
            "extraction": record.extraction_json, "attempts": attempts}


@router.get("/{invoice_id}/original", response_class=Response)
def original_file(invoice_id: UUID, preview: bool = False, page: int = Query(1, ge=1, le=20),
                  repository: InvoiceRepository = Depends(current_repository)):
    file = repository.original(invoice_id)
    if file is None:
        raise Failure(404, "not_found", "Original not found.")
    data = objects.object_store().read(file)
    headers = {"X-Content-Type-Options": "nosniff"}
    if preview:
        try:
            image, count = render_preview(data, file.media_type, page)
        except (OSError, SubprocessError, ValueError, Image.DecompressionBombError):
            raise Failure(422, "preview_failed", "Cannot display this page.") from None
        headers["X-Page-Count"] = str(count)
        return Response(image, media_type="image/png", headers=headers)
    headers["Content-Disposition"] = "attachment; filename*=UTF-8''" + quote(file.filename, safe="")
    return Response(data, media_type=file.media_type, headers=headers)
