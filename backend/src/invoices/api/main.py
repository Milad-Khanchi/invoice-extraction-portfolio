"""Run with uvicorn invoices.api.main:app --no-access-log."""
from datetime import datetime, timezone
import json
import os
from shutil import which
from time import perf_counter
from uuid import uuid4

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException

from .. import tracing
from ..openrouter import MODELS
from ..persistence.objects import StorageError
from ..persistence.repository import InvoiceRepository
from ..services.uploads import SavedUpload
from . import auth, history
from .auth import current_repository
from .contracts import Error, Extraction, SavedInvoice
from .service import Failure, MAX_FILE, process

app = FastAPI(title="Invoice extraction", version="1.0.0")
app.include_router(auth.router)
app.include_router(history.router)
app.state.active = 0
MAX_ACTIVE = 2
MAX_BODY = MAX_FILE + 64 * 1024


def model():
    return os.getenv("MODEL", MODELS[0])


def key():
    return os.getenv("OPENROUTER_API_KEY", "").strip()


def log(request: Request, event: str, **fields):
    print(json.dumps({
        "timestamp": datetime.now(timezone.utc).isoformat(), "service": "invoice-api",
        "version": app.version, "request_id": request.state.request_id, "event": event,
        "severity": "error" if event.endswith("failed") else "info", **fields,
    }), flush=True)


@app.middleware("http")
async def observe(request: Request, call_next):
    request.state.request_id = uuid4().hex
    start = perf_counter()
    try:
        if request.url.path.rstrip("/") == "/v1/session" and request.method == "POST":
            length = request.headers.get("content-length", "")
            if not length.isdigit() or len(length) > 5 or int(length) > 4096:
                raise Failure(413, "login_size", "Sign-in requires a small fixed-length request.")
        response = await call_next(request)
    except Failure as exc:
        response = error(request, exc)
    except StorageError:
        response = error(request, Failure(503, "original_unavailable", "Original file storage unavailable."))
    except SQLAlchemyError:
        response = error(request, Failure(503, "storage_failed", "Database unavailable."))
    except Exception:
        response = error(request, Failure(500, "internal_error", "Unexpected service error."))
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["Cache-Control"] = "no-store"
    log(request, "request_completed" if response.status_code < 400 else "request_failed",
        status=response.status_code, duration_ms=round((perf_counter() - start) * 1000))
    return response


@app.exception_handler(Failure)
def error(request: Request, exc: Failure):
    return JSONResponse(status_code=exc.status, content=Error(
        code=exc.code, message=exc.message, request_id=request.state.request_id).model_dump())


@app.exception_handler(RequestValidationError)
def invalid_request(request: Request, exc: RequestValidationError):
    # Never return validation input, especially credentials.
    return error(request, Failure(422, "invalid_request", "Check request fields."))


@app.get("/health/live")
async def live():
    return {"status": "alive"}


@app.get("/health/ready")
def ready():
    if auth.saved_mode():
        if not os.getenv("DATABASE_URL"):
            raise Failure(503, "not_ready", "Configure the database.")
        with auth.engine().connect() as connection:
            connection.exec_driver_sql("SELECT 1 FROM sessions LIMIT 0")
    if not key() or model() not in MODELS or not all(
        which(tool) for tool in ("pdfinfo", "pdftotext", "pdftoppm", "tesseract")
    ):
        raise Failure(503, "not_ready", "Check model configuration and document tools.")
    return {"status": "ready"}


UPLOAD = {"requestBody": {"required": True, "content": {"multipart/form-data": {
    "schema": {"type": "object", "required": ["file"], "properties": {
        "file": {"type": "string", "format": "binary"}}}}}}}


@app.post("/v1/extractions", response_model=Extraction, response_model_exclude_unset=True,
          openapi_extra=UPLOAD,
          responses={n: {"model": Error} for n in (400, 403, 413, 415, 422, 502, 503)})
async def upload(request: Request):
    """Extract one document without storing it. A request can incur provider fees."""
    if auth.saved_mode():
        raise Failure(403, "saved_mode", "Use the authenticated invoice endpoint.")
    return await handle_upload(request)


@app.post("/v1/invoices", status_code=201, response_model=SavedInvoice,
          response_model_exclude_unset=True,
          openapi_extra={**UPLOAD, "parameters": [
              {"name": "Idempotency-Key", "in": "header", "required": True,
               "schema": {"type": "string", "minLength": 1, "maxLength": 128}}]},
          responses={n: {"model": Error} for n in (400, 401, 403, 409, 413, 415, 422, 502, 503)})
async def save_invoice(request: Request, response: Response,
                       repository: InvoiceRepository = Depends(current_repository)):
    """Requires a trusted session. The server derives the tenant and creator from the session."""
    keys = request.headers.getlist("idempotency-key")
    if len(keys) != 1 or not keys[0].strip() or len(keys[0]) > 128:
        raise Failure(400, "invalid_key", "Provide one Idempotency-Key of 1 to 128 characters.")
    saved = await handle_upload(request, repository=repository, idempotency_key=keys[0])
    response.headers["Idempotency-Replayed"] = str(saved.replayed).lower()
    invoice = saved.invoice
    return SavedInvoice(invoice_id=invoice.invoice_id, created_at=invoice.created_at,
                        updated_at=invoice.updated_at, status=invoice.status,
                        extraction=invoice.extraction_json)


async def handle_upload(request: Request, *, repository=None, idempotency_key=""):
    length = request.headers.get("content-length", "")
    if not length.isdigit() or len(length) > 12:
        raise Failure(400, "length_required", "Send a fixed-length multipart request.")
    if int(length) > MAX_BODY:
        raise Failure(413, "too_large", "File exceeds 20 MiB.")
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise Failure(403, "cross_site", "Use the local invoice app.")
    if app.state.active >= MAX_ACTIVE:
        raise Failure(503, "busy", "All extraction slots are busy. Try later.")
    app.state.active += 1
    try:
        async with request.form(max_files=1, max_fields=0) as form:
            file = form.get("file")
            if not isinstance(file, UploadFile):
                raise Failure(400, "file_required", "Send one file in the file field.")
            run_id = request.state.request_id
            document_id = uuid4().hex
            with tracing.document(run_id, document_id):
                result = await run_in_threadpool(
                    process, file.file, key(), model(), os.getenv("VISION") == "1",
                    lambda event, **fields: log(request, event, document_id=document_id, **fields),
                    filename=file.filename or "", repository=repository, idempotency_key=idempotency_key)
        if isinstance(result, SavedUpload):
            return result
        log(request, "verified", decision=result["routing"]["decision"],
            fallback=result["routing"].get("fallback_status"),
            reasons=[r["code"] for r in result["review_reasons"]])
        return result
    except HTTPException:
        raise Failure(400, "invalid_upload", "Send exactly one multipart file.") from None
    finally:
        app.state.active -= 1
