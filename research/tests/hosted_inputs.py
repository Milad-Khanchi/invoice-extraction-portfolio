"""Prepare only pinned public and synthetic development examples."""
import hashlib
import json

from benchmark import cases
from run_ingestion import FIXTURES
from semantic_inputs import collect


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def prepare(folder):
    folder.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((FIXTURES / "manifest.json").read_text())
    for case in manifest["cases"]:
        path = FIXTURES / case["file"]
        if path.resolve().parent != FIXTURES or hashlib.sha256(path.read_bytes()).hexdigest() != case["sha256"]:
            raise ValueError("Unexpected public fixture")
    records = collect(folder)
    records.extend(dict(id=c["id"], text=c["text"], ingest_ms=0) for c in cases("review"))
    if len(records) != 10 or len({r["id"] for r in records}) != 10:
        raise ValueError("Expected exactly ten distinct fixtures")
    return records
