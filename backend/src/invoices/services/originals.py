"""Build display metadata and render a single inert preview page."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from ..ingestion import display_image, page_count, run
from ..persistence.models import Original


def metadata(name: str, header: bytes, size: int, digest: bytes) -> Original:
    if header.startswith(b"%PDF-"):
        media, suffix = "application/pdf", ".pdf"
    elif header.startswith(b"\x89PNG"):
        media, suffix = "image/png", ".png"
    else:
        media, suffix = "image/jpeg", ".jpg"
    stem = Path(name.replace("\\", "/")).stem
    stem = "".join(c for c in stem if c.isprintable()).strip(" .") or "invoice"
    return Original(object_id=uuid4(), filename=stem[:240] + suffix, media_type=media,
                    size_bytes=size, sha256=digest)


def preview(data: bytes, media_type: str, page: int) -> tuple[bytes, int]:
    with TemporaryDirectory() as folder:
        path = Path(folder) / "source"
        path.write_bytes(data)
        count = page_count(path) if media_type == "application/pdf" else 1
        if not 1 <= page <= count:
            raise ValueError("Invalid page")
        if media_type == "application/pdf":
            prefix = path.with_name("preview")
            run("pdftoppm", "-f", str(page), "-l", str(page), "-singlefile",
                "-scale-to", "1500", "-png", path, prefix)
            return prefix.with_suffix(".png").read_bytes(), count
        image = display_image(path)
        image.thumbnail((1500, 1500))
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue(), count
