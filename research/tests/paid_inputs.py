"""Explicit paid OpenRouter trial, with a separate cache from free screening."""
from concurrent.futures import ThreadPoolExecutor
import argparse
import json
import os
from pathlib import Path
from time import monotonic

from benchmark import cases, inputs
from hosted_inputs import digest, prepare
from invoices.openrouter import MAX_TOKENS, PAID_MODELS, ProviderError, complete, request
from semantic_inputs import PROMPT

ROOT = Path("scratch/openrouter-paid")
DEV_ROOT = Path("scratch/openrouter-paid-dev")


def dev_records():
    texts = inputs(cases("dev"))
    if len(texts) != 40:
        raise ProviderError("unexpected_dev_split")
    return [{"id": k, "text": v} for k, v in texts.items()]


def cache_path(model, row, folder=None):
    settings = [model, PROMPT, MAX_TOKENS, 0, row["id"], row["text"], "paid-v1"]
    return (folder or ROOT) / (digest(json.dumps(settings)) + ".json")


def collect_one(model, row, key, folder):
    path = cache_path(model, row, folder)
    if path.exists():
        return json.loads(path.read_text())
    start = monotonic()
    try:
        result = complete(model, PROMPT, row["text"], key, paid=True)
    except ProviderError as exc:
        if str(exc) in {"http_401", "http_402", "http_403", "dns_failure", "certificate_verification_failed"}:
            raise
        result = {"error": str(exc), "inference_ms": round((monotonic() - start) * 1000)}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(result))
    tmp.replace(path)
    return result


def generate(records, models, key, folder=None):
    folder = folder or ROOT
    with ThreadPoolExecutor(max_workers=len(models)) as pool:
        for row in records:
            futures = {m: pool.submit(collect_one, m, row, key, folder) for m in models}
            for m, future in futures.items():
                result = future.result()
                print(m, row["id"], result.get("error", "received"),
                      "USD", result.get("cost_usd"), flush=True)
    (folder / "models.json").write_text(json.dumps(models, indent=2))
    print("Completed", len(records), "cases per model")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev", action="store_true")
    args = parser.parse_args()
    folder = DEV_ROOT if args.dev else ROOT
    key = os.environ.pop("OPENROUTER_API_KEY", "").strip()
    if not key:
        raise ProviderError("missing_OPENROUTER_API_KEY")
    catalog = {m["id"]: m["pricing"] for m in request("models")["data"] if m["id"] in PAID_MODELS}
    models = [m for m in PAID_MODELS if m in catalog]
    if not models:
        raise ProviderError("models_unavailable")
    for m in PAID_MODELS:
        if m not in catalog:
            print("Unavailable in catalog:", m)
    folder.mkdir(parents=True, exist_ok=True)
    records = dev_records() if args.dev else prepare(folder)
    prices = {m: {k: float(catalog[m].get(k) or 0) for k in ("prompt", "completion", "request")}
              for m in models}
    estimate = sum(price["prompt"] * (len((PROMPT + r["text"]).encode()) + 256)
                   + price["completion"] * MAX_TOKENS + price["request"]
                   for price in prices.values() for r in records)
    print("Paid models:", *models, flush=True)
    print(f"Full pass at maximum output, estimated USD {estimate:.4f}", flush=True)
    (folder / "prices.json").write_text(json.dumps(prices, indent=2))
    generate(records, models, key, folder)


if __name__ == "__main__":
    try:
        main()
    except ProviderError as exc:
        raise SystemExit(f"Paid OpenRouter trial stopped: {exc}") from None
