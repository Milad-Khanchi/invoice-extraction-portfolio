"""Explicit live trial on six public transcripts and four synthetic review cases."""
import json
import os
from pathlib import Path
import sys
from time import monotonic, sleep

from hosted_inputs import digest, prepare
from invoices.openrouter import ProviderError, complete, free_models, MAX_TOKENS
from semantic_inputs import PROMPT

ROOT = Path("scratch/openrouter")
PREFERRED = (
    "nvidia/nemotron-3.5-lightning:free",
    "prime-intellect/intellect-4:free",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
    "openai/gpt-oss-120b:free", "qwen/qwen3-coder:free", "meta-llama/llama-3.3-70b-instruct:free",
)


def select(available, requested):
    if requested:
        if len(set(requested)) != len(requested) or len(requested) > 3 or not set(requested) <= set(available):
            raise ProviderError("select_one_to_three_distinct_available_free_models")
        return requested
    ranked = [model for model in PREFERRED if model in available]
    ranked.extend(m for m in sorted(available) if m not in ranked)
    chosen = []
    for model in ranked:
        if model.split("/")[0] not in {m.split("/")[0] for m in chosen}:
            chosen.append(model)
        if len(chosen) == 3:
            break
    chosen.extend(m for m in ranked if m not in chosen)
    chosen = chosen[:3]
    if len(chosen) != 3:
        print("Available free models:", *available)
        raise ProviderError("specify_MODELS_from_catalog")
    return chosen


def cache_path(model, row):
    identity = json.dumps([model, PROMPT, MAX_TOKENS, 0, row["id"], row["text"]])
    return ROOT / (digest(identity) + ".json")


def generate(records, models, key):
    last = None
    throttled = {model: 0 for model in models}
    for row in records:
        for model in models:
            path = cache_path(model, row)
            if path.exists():
                continue
            if throttled[model] >= 2:
                path.write_text(json.dumps({"error": "skipped_throttled", "inference_ms": 0}))
                continue
            if last is not None:
                sleep(max(0, last + 3.1 - monotonic()))
            last = monotonic()
            print(model, row["id"], flush=True)
            try:
                result = complete(model, PROMPT, row["text"], key)
                throttled[model] = 0
            except ProviderError as exc:
                print("Call failed", str(exc), flush=True)
                if str(exc) in {"http_401", "http_402", "http_403", "unexpected_cost"}:
                    raise
                if str(exc) == "http_429":
                    throttled[model] += 1
                    if throttled[model] >= 2:
                        print("Skipping remaining calls for throttled model", model, flush=True)
                result = {"error": str(exc), "inference_ms": round((monotonic() - last) * 1000)}
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(result))
            tmp.replace(path)
    (ROOT / "models.json").write_text(json.dumps(models, indent=2))
    print("Ready for make score-openrouter")


def main():
    key = os.environ.pop("OPENROUTER_API_KEY", "").strip()
    if not key:
        raise ProviderError("set_OPENROUTER_API_KEY_in_root_dotenv")
    plan = ROOT / "plan.json"
    requested = sys.argv[1:] or (json.loads(plan.read_text()) if plan.exists() else [])
    models = select(free_models(), requested)
    ROOT.mkdir(parents=True, exist_ok=True)
    plan.write_text(json.dumps(models, indent=2))
    print("Free models:", *models, flush=True)
    generate(prepare(ROOT), models, key)


if __name__ == "__main__":
    try:
        main()
    except ProviderError as error:
        sys.exit(f"OpenRouter stopped: {error}")
