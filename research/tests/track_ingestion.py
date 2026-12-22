"""Compare local OCR modes on public dev files and export portable MLflow results."""

import hashlib
import json
from pathlib import Path
import platform
import re
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter

from run_ingestion import FIXTURES, ingest


RESULTS = Path("results").resolve()
REPEATS = 3


def count_rows(text, expected):
    lines = [" ".join(line.casefold().split()) for line in text.splitlines()]
    matched = 0
    for row in expected:
        description = " ".join(row["description"].casefold().split())
        amount = f"{row['amount']:,.2f}"
        formats = {amount, amount.replace(",", " "), amount.replace(",", "")}
        for index, line in enumerate(lines):
            if description in line and any(
                re.search(r"(?<![\d.,])" + re.escape(value) + "$", line) for value in formats
            ):
                matched += 1
                lines.pop(index)
                break
    return matched


def measure(case, psm, trial):
    with TemporaryDirectory() as tmp:
        start = perf_counter()
        route, text = ingest(FIXTURES / case["file"], Path(tmp), case["pages"], psm=psm)
        elapsed = round((perf_counter() - start) * 1000, 2)
    expected = case["expected"]["lines"]
    return {
        "id": case["doc_id"], "trial": trial, "route": route, "elapsed_ms": elapsed,
        "paired_format": "derived_from" in case, "rows": len(expected),
        "retained": count_rows(text, expected),
        "invoice_number_present": case["expected"]["invoice_number"] in text,
    }


def summarize(records):
    primary = [row for row in records if not row["paired_format"]]
    ocr = [row for row in primary if row["route"] == "image_ocr"]
    return {
        "row_retention": sum(row["retained"] for row in primary) / sum(row["rows"] for row in primary),
        "ocr_row_retention": sum(row["retained"] for row in ocr) / sum(row["rows"] for row in ocr),
        "invoice_number_presence": sum(row["invoice_number_present"] for row in primary) / len(primary),
        "median_image_ms": median(row["elapsed_ms"] for row in ocr),
        "provider_calls": 0,
        "api_cost_usd": 0,
    }


def version(*command):
    return subprocess.check_output(command, stderr=subprocess.STDOUT, text=True).splitlines()[0]


def setup_experiment(runner, name="invoice-ingestion-dev-v1"):
    import mlflow

    manifest = (FIXTURES / "manifest.json").read_bytes()
    cases = json.loads(manifest)["cases"]
    for case in cases:
        if hashlib.sha256((FIXTURES / case["file"]).read_bytes()).hexdigest() != case["sha256"]:
            raise ValueError(f"Changed fixture: {case['doc_id']}")
    local = RESULTS / "local"
    local.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(f"sqlite:///{local / 'mlflow.db'}")
    if mlflow.get_experiment_by_name(name) is None:
        mlflow.create_experiment(name, artifact_location=(local / "artifacts" / name).as_uri())
    mlflow.set_experiment(name)
    params = {
        "manifest_sha256": hashlib.sha256(manifest).hexdigest(),
        "git_commit": version("git", "rev-parse", "HEAD"),
        "dirty": bool(subprocess.check_output(["git", "status", "--porcelain"])),
        "runner_sha256": hashlib.sha256(b"".join(path.read_bytes() for path in
            dict.fromkeys([Path(runner), Path(__file__), Path(__file__).with_name("run_ingestion.py")])
        )).hexdigest(),
        "platform": platform.platform(), "python": platform.python_version(),
        "mlflow": mlflow.__version__, "poppler": version("pdftotext", "-v"),
        "tesseract": version("tesseract", "--version"), "repeats": REPEATS,
        "language": "eng", "dpi": 200,
    }
    return cases, params


def main():
    import mlflow

    cases, params = setup_experiment(__file__)
    with mlflow.start_run(run_name="compare-ocr") as parent:
        run_id = parent.info.run_id
        directory = RESULTS / "runs" / run_id
        directory.mkdir(parents=True)
        mlflow.log_params(params)
        observations = {3: [], 6: []}
        for trial in range(1, REPEATS + 1):
            for case in cases:
                for mode in ([3, 6] if trial % 2 else [6, 3]):
                    observations[mode].append(measure(case, mode, trial))
        summary = {"run_id": run_id, "params": params, "flows": {}}
        for mode, rows in observations.items():
            with mlflow.start_run(run_name=f"psm-{mode}", nested=True) as child:
                mlflow.log_params({**params, "psm": mode})
                metrics = summarize(rows)
                mlflow.log_metrics(metrics)
                summary["flows"][str(mode)] = {"run_id": child.info.run_id, **metrics}
                path = directory / f"psm-{mode}.json"
                path.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
                mlflow.log_artifact(str(path))
        path = directory / "summary.json"
        path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        mlflow.log_artifact(str(path))
        print(path)


if __name__ == "__main__":
    main()
