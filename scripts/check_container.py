"""Exercise the backend runtime inside a running container without a model call."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFont

from invoices.ingestion import ingest
from invoices.persistence.objects import LocalStore, object_store


def check():
    if os.getuid() == 0:
        raise SystemExit("The backend must run as a non-root user.")
    with TemporaryDirectory() as folder:
        path = Path(folder) / "check.pdf"
        image = Image.new("RGB", (900, 240), "white")
        draw = ImageDraw.Draw(image)
        draw.text((50, 60), "INVOICE 4826", fill="black", font=ImageFont.load_default(size=80))
        image.save(path, "PDF", resolution=144)
        pages = ingest(path)
        if len(pages) != 1 or pages[0].method != "pdf_ocr" or "4826" not in pages[0].text:
            raise SystemExit("The synthetic PDF did not pass OCR.")
    print("Non-root runtime, PDF rendering and English OCR passed.")
    if os.getenv("INVOICE_MODE") == "saved":
        store = object_store()
        if isinstance(store, LocalStore):
            with TemporaryDirectory(dir=store.root) as folder:
                probe = Path(folder) / "probe"
                probe.write_bytes(b"check")
                if probe.read_bytes() != b"check":
                    raise SystemExit("Original storage probe failed.")
            print("Local original storage passed a temporary write and read check.")
        else:
            print("External object storage configured. Skipping local directory check.")


if __name__ == "__main__":
    check()
