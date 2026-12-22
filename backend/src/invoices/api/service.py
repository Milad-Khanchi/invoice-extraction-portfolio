"""Bound the upload and isolate the paid provider from the HTTP layer."""
from dataclasses import dataclass
from pathlib import Path
from subprocess import SubprocessError
from tempfile import TemporaryDirectory
from typing import BinaryIO

from PIL import Image
from sqlalchemy.exc import SQLAlchemyError

from ..openrouter import MODELS, complete, complete_vision
from ..persistence.repository import InvoiceRepository, UploadConflict
from ..services.uploads import SavedUpload, save_upload
from ..pipeline import extract
from ..provider import ProviderError

MAX_FILE = 20 * 1024**2


@dataclass
class Failure(Exception):
    status: int
    code: str
    message: str


def process(stream: BinaryIO, key: str, model: str, vision: bool, log, *,
            repository: InvoiceRepository | None = None, idempotency_key: str = "",
            filename: str = "") -> dict | SavedUpload:
    if not key or model not in MODELS:
        raise Failure(503, "not_configured", "The extraction service is not configured.")
    header = stream.read(8)
    if not header.startswith((b"%PDF-", b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
        raise Failure(415, "unsupported_format", "Choose a PDF, PNG or JPEG file.")

    def call(route, fn, content):
        log("model_started", route=route, model=model)
        try:
            answer, usage = fn(content, model, key)
        except ProviderError as exc:
            log("model_failed", route=route, reason=str(exc))
            raise
        log("model_completed", route=route, model=model, **usage)
        return answer, usage

    def generate(text):
        return call("text", complete, text)

    def images(pages):
        return call("vision", complete_vision, pages)

    with TemporaryDirectory() as folder:
        path = Path(folder) / "document"
        with path.open("wb") as output:
            output.write(header)
            while chunk := stream.read(64 * 1024):
                if output.tell() + len(chunk) > MAX_FILE:
                    raise Failure(413, "too_large", "File exceeds 20 MiB.")
                output.write(chunk)
        try:
            if repository is not None:
                return save_upload(path, repository, idempotency_key, model, generate,
                                   images if vision else None, log, filename=filename)
            return extract(path, lambda text: generate(text)[0],
                           vision=(lambda pages: images(pages)[0]) if vision else None)
        except UploadConflict:
            raise Failure(409, "upload_conflict", "Upload key is active or already used.") from None
        except PermissionError:
            raise Failure(403, "membership_required", "Invalid tenant membership.") from None
        except SQLAlchemyError:
            raise Failure(503, "storage_failed", "Invoice storage is unavailable.") from None
        except ProviderError:
            raise Failure(502, "provider_failed", "The model request failed.") from None
        except FileNotFoundError:
            raise Failure(503, "dependency_missing", "Document tools are unavailable.") from None
        except (ValueError, ArithmeticError, OSError, SubprocessError, Image.DecompressionBombError):
            raise Failure(422, "extraction_failed", "Could not extract a valid invoice.") from None
