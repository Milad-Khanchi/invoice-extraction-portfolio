"""Read native text per page and OCR sparse pages locally."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps


@dataclass(frozen=True)
class Page:
    text: str
    method: str
    confidences: tuple[float, ...] = ()


def run(*args) -> str:
    return subprocess.run(
        args, check=True, timeout=45, capture_output=True, encoding="utf-8",
        env={**os.environ, "LC_ALL": "C", "OMP_THREAD_LIMIT": "1"},
    ).stdout


def ocr(path: Path, method: str) -> Page:
    tsv = run("tesseract", path, "stdout", "-l", "eng", "--psm", "6", "tsv")
    lines = {}
    confidence = []
    for row in tsv.splitlines()[1:]:
        cells = row.split("\t", 11)
        if len(cells) != 12 or cells[0] != "5" or not cells[-1].strip():
            continue
        lines.setdefault(tuple(cells[1:5]), []).append(cells[-1])
        confidence.append(float(cells[-2]))
    return Page("\n".join(" ".join(words) for words in lines.values()), method, tuple(confidence))


def native_usable(text: str) -> bool:
    return (len(text.strip()) >= 80 and "\ufffd" not in text
            and len(re.findall(r"\d+[.,]\d{2}\b", text)) >= 3)


def page_count(path: Path) -> int:
    count = re.search(r"^Pages:\s+(\d+)", run("pdfinfo", path), re.M)
    if not count or not 1 <= int(count[1]) <= 20:
        raise ValueError("Invalid page count")
    return int(count[1])


def pdf_pages(path: Path, temp: Path) -> list[Page]:
    count = page_count(path)
    pages = []
    for i in range(1, count + 1):
        selection = ("-f", str(i), "-l", str(i))
        text = run("pdftotext", "-layout", *selection, path, "-").replace("\f", "")
        if native_usable(text):
            pages.append(Page(text, "pdf_text"))
        else:
            prefix = temp / "page"
            run("pdftoppm", *selection, "-singlefile", "-scale-to", "2400",
                "-gray", "-png", path, prefix)
            pages.append(ocr(prefix.with_suffix(".png"), "pdf_ocr"))
    return pages


def display_image(path: Path) -> Image.Image:
    with Image.open(path, formats=["JPEG", "PNG"]) as image:
        if image.width * image.height > 25_000_000 or getattr(image, "n_frames", 1) != 1:
            raise ValueError("Unsupported image dimensions or frames")
        display = ImageOps.exif_transpose(image).convert("RGBA")
        canvas = Image.new("RGB", display.size, "white")
        canvas.paste(display, mask=display.getchannel("A"))
        return canvas


def ingest(source: Path) -> list[Page]:
    path = source.resolve(strict=True)
    if not path.is_file() or not 0 < path.stat().st_size <= 20 * 1024**2:
        raise ValueError("Invalid input size")
    with path.open("rb") as stream:
        header = stream.read(8)
    with TemporaryDirectory() as folder:
        temp = Path(folder)
        if header.startswith(b"%PDF-"):
            return pdf_pages(path, temp)
        display_image(path).save(temp / "image.png")
        return [ocr(temp / "image.png", "image_ocr")]
