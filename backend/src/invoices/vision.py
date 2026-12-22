"""Render bounded full-page requests and protect verified values during repair."""
from io import BytesIO
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from PIL import Image

from .extraction import Invoice, Item, decode
from .ingestion import display_image, run

MAX_PAGES = 4
MAX_JPEG_BYTES = 8 * 1024**2


def render(source: Path, count: int) -> list[bytes]:
    if not 1 <= count <= MAX_PAGES:
        raise ValueError("Page budget exceeded")
    path = source.resolve(strict=True)
    with path.open("rb") as stream:
        pdf = stream.read(5) == b"%PDF-"
    images = []
    with TemporaryDirectory() as folder:
        for page in range(1, count + 1):
            if pdf:
                prefix = Path(folder) / "page"
                run("pdftoppm", "-f", str(page), "-l", str(page), "-singlefile",
                    "-scale-to", "2000", "-png", path, prefix)
                image_path = prefix.with_suffix(".png")
            else:
                image_path = path
            image = display_image(image_path)
            image.thumbnail((2000, 2000), Image.Resampling.LANCZOS)
            buffer = BytesIO()
            image.save(buffer, format="JPEG", quality=93)
            images.append(buffer.getvalue())
            if sum(map(len, images)) > MAX_JPEG_BYTES:
                raise ValueError("Image budget exceeded")
    return images


def targets(result: dict) -> list[str]:
    fields = result["scores"]["fields"]
    return sorted({path.split("[")[0] for issue in result["review_reasons"]
                   for path in issue["fields"] if fields.get(path, 0) < 100})


def same_line(original: Item, replacement: Item) -> bool:
    def description(item):
        return " ".join(re.sub(r",(?=\s)", "", item.description or "").casefold().split())

    return (description(original) == description(replacement)
            and original.quantity == replacement.quantity
            and original.unit_price == replacement.unit_price
            and original.total == replacement.total)


def repair(original: Invoice, before: dict, answer: str) -> Invoice:
    candidate = decode(answer)
    patch = candidate.model_dump(include=set(targets(before)), exclude_none=False)
    # Do not let a missing prediction erase an existing scalar.
    patch = {k: v for k, v in patch.items() if v is not None}
    if "line_items" in patch:
        if not candidate.line_items:
            raise ValueError("Missing replacement table")
        # Each verified row must survive in order, including duplicate occurrences.
        remaining = enumerate(candidate.line_items)
        scores = before["scores"]
        for i, item in enumerate(original.line_items):
            verified = all(scores["fields"][f"line_items[{i}].{key}"] == 100
                           for key in item.model_dump())
            if verified and scores["checks"][f"row_{i}_mismatch"] == "pass":
                match = next((j for j, row in remaining if same_line(item, row)), None)
                if match is None:
                    raise ValueError("Changed verified row")
                patch["line_items"][match] = item.model_dump()
    return Invoice.model_validate({**original.model_dump(), **patch})
