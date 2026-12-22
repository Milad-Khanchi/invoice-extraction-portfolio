"""OpenRouter text completions. Keep credentials and response bodies out of errors."""
from http.client import HTTPException, HTTPSConnection
import json
import re
from socket import gaierror
import ssl
from time import perf_counter

from .provider import MAX_TOKENS, ProviderError, tls_context

HOST = "openrouter.ai"
PAID_MODELS = (
    "openai/gpt-5.4-nano",
    "openai/gpt-5.4-mini",
    "google/gemini-3.1-flash-lite",
    "anthropic/claude-haiku-4.5",
)


def request(path, payload=None, key=None):
    connection = HTTPSConnection(HOST, timeout=90, context=tls_context())
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        body = None if payload is None else json.dumps(payload)
        connection.request("GET" if body is None else "POST", "/api/v1/" + path, body, headers)
        response = connection.getresponse()
        if response.status != 200:
            raise ProviderError(f"http_{response.status}")
        data = json.loads(response.read(8_000_000))
        if not isinstance(data, dict) or "error" in data:
            raise ProviderError("provider_error")
        return data
    except gaierror:
        raise ProviderError("dns_failure") from None
    except ssl.SSLCertVerificationError:
        raise ProviderError("certificate_verification_failed") from None
    except TimeoutError:
        raise ProviderError("timeout") from None
    except (OSError, HTTPException, ValueError) as error:
        raise ProviderError("transport_" + type(error).__name__) from None
    finally:
        connection.close()


def free_id(model):
    return bool(re.fullmatch(r"[\w.-]+/[\w.-]+:free", model, re.ASCII))


def free_models():
    entries = request("models").get("data", [])
    return sorted(entry["id"] for entry in entries
                  if free_id(entry["id"]) and
                  all(entry.get("pricing", {}).get(k) in ("0", 0) for k in ("prompt", "completion"))
                  and entry["pricing"].get("request", "0") in ("0", 0)
                  and "text" in entry.get("architecture", {}).get("input_modalities", [])
                  and "text" in entry["architecture"].get("output_modalities", []))


def complete(model, prompt, text, key, *, paid=False):
    if not key or not (model in PAID_MODELS if paid else free_id(model)):
        raise ProviderError("invalid_configuration")
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": text}],
        "temperature": 0, "max_tokens": MAX_TOKENS, "stream": False,
    }
    if not paid:
        payload["provider"] = {"max_price": {"prompt": 0, "completion": 0}}
    elif model.startswith("openai/"):
        payload["reasoning"] = {"effort": "none"}
    start = perf_counter()
    data = request("chat/completions", payload, key)
    try:
        usage = data.get("usage") or {}
        if not paid and float(usage.get("cost") or 0) != 0:
            raise ProviderError("unexpected_cost")
        choice = data["choices"][0]
        content = choice["message"]["content"]
        finish = choice.get("finish_reason")
        result = {
            "served_model": data["model"], "provider": data.get("provider"),
            "input_tokens": int(usage.get("prompt_tokens", 0)),
            "output_tokens": int(usage.get("completion_tokens", 0)),
            "inference_ms": round((perf_counter() - start) * 1000),
        }
        if paid:
            result["cost_usd"] = float(usage["cost"]) if usage.get("cost") is not None else None
            result["cached_tokens"] = int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        if finish != "stop" or not isinstance(content, str):
            known = {"length", "content_filter", "tool_calls", "error", "stop"}
            return dict(result, error="incomplete_output",
                        finish_reason=finish if finish in known else "unknown")
        return dict(result, answer=content, finish_reason="stop")
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        raise ProviderError("malformed_response") from None
