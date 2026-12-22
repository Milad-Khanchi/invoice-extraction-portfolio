"""Verify local service wiring without providing invoice data or calling a model."""
import argparse
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--port", type=int, default=5173)
parser.add_argument("--mode", choices=["local", "saved"])
args = parser.parse_args()
base = f"http://127.0.0.1:{args.port}"


def check(path, expected, body=None):
    try:
        response = urlopen(Request(base + path, data=body), timeout=5)
    except HTTPError as exc:
        response = exc
    with response:
        payload = json.load(response)
        if response.status not in expected or not expected[response.status].items() <= payload.items():
            raise SystemExit(f"Unexpected response from {path} ({response.status})")
        print(path, response.status)
        return response.status


with urlopen(base + "/", timeout=5) as response:
    if b'id="root"' not in response.read():
        raise SystemExit("Missing frontend root element")
    print("/", response.status)

check("/health/live", {200: {"status": "alive"}})
check("/health/ready", {200: {"status": "ready"}})
mode = check("/v1/session", {200: {"mode": "local"}, 401: {"code": "authentication_required"}})
if args.mode and mode != {"local": 200, "saved": 401}[args.mode]:
    raise SystemExit("Unexpected workspace mode")
if mode == 401:
    check("/v1/invoices", {401: {"code": "authentication_required"}})
    check("/v1/extractions", {403: {"code": "saved_mode"}}, b"")
else:
    check("/v1/extractions", {400: {"code": "file_required"}}, b"")
