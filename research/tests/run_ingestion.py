"""Reproduce the local ingestion experiment on the pinned public fixtures."""

import hashlib
import json
from pathlib import Path
import subprocess
from time import perf_counter

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "raw"
OUTPUT = Path("scratch/raw-benchmark")


def run(*args):
    result = subprocess.run(
        args, check=True, capture_output=True, encoding="utf-8", timeout=60,
    )
    return result.stdout


def ingest(source, output, page_count, *, psm=3):
    if source.suffix == ".pdf":
        embedded = run("pdftotext", "-layout", str(source), "-")
        if embedded.strip():
            return "pdf_text", embedded
        prefix = output / "page"
        run("pdftoppm", "-r", "200", "-gray", "-png", str(source), str(prefix))
        images = sorted(output.glob("page-*.png"))
        if len(images) != page_count:
            raise ValueError("Unexpected rendered page count")
        route = "pdf_ocr"
    else:
        images = [source]
        route = "image_ocr"
    return route, "\n\f\n".join(
        run("tesseract", str(image), "stdout", "-l", "eng", "--psm", str(psm))
        for image in images
    )


def main():
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    results = []
    for case in manifest["cases"]:
        source = FIXTURES / case["file"]
        if hashlib.sha256(source.read_bytes()).hexdigest() != case["sha256"]:
            raise ValueError(f"Fixture checksum mismatch for {source.name}")
        output = OUTPUT / case["doc_id"]
        output.mkdir(parents=True, exist_ok=True)
        start = perf_counter()
        route, transcript = ingest(source, output, case["pages"])
        elapsed_ms = round((perf_counter() - start) * 1000)
        (output / "transcript.txt").write_text(transcript, encoding="utf-8")
        results.append({
            "case": case["doc_id"],
            "route": route,
            "elapsed_ms": elapsed_ms,
            "characters": len(transcript.strip()),
        })
    (OUTPUT / "run.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
