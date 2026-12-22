"""Check the Iowa Cloud Run service. Probe health and optional saved-mode session checks."""

import argparse
import os
import re
import subprocess
import sys

import httpx2

def gcloud(*args):
    project = os.environ.get("GOOGLE_CLOUD_PROJECT")
    if not project:
        raise SystemExit("Set GOOGLE_CLOUD_PROJECT to your deployment project ID.")
    return subprocess.check_output(
        ["gcloud", *args, f"--project={project}", "--quiet"],
        env={**os.environ, "CLOUDSDK_CORE_DISABLE_FILE_LOGGING": "true"},
        stderr=subprocess.DEVNULL, timeout=45, text=True,
    ).strip()


def check(client, *, saved=False):
    for path in ("/health/live", "/health/ready"):
        response = client.get(path)
        print("Anonymous", path, response.status_code)
        if response.status_code not in (401, 403):
            raise SystemExit("Expected Cloud Run to deny anonymous access.")

    token = gcloud("auth", "print-identity-token")
    if not token:
        raise SystemExit("No Google identity token returned.")
    client.headers["Authorization"] = f"Bearer {token}"
    for path, status in (("/health/live", "alive"), ("/health/ready", "ready")):
        response = client.get(path)
        print("Authenticated", path, response.status_code)
        if response.status_code != 200 or response.json() != {"status": status}:
            raise SystemExit("Authenticated health check failed.")
    if saved:
        for path in ("/v1/session", "/v1/invoices"):
            response = client.get(path)
            print("Without app session", path, response.status_code)
            detail = response.json() if response.status_code == 401 else None
            if not isinstance(detail, dict) or detail.get("code") != "authentication_required":
                raise SystemExit("Expected saved mode to require an app session.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--saved", action="store_true", help="Verify saved mode requires a session")
    args = parser.parse_args()
    url = gcloud("run", "services", "describe", "invoice-backend", "--region=us-central1",
                 "--format=value(status.url)")
    if not re.fullmatch(r"https://invoice-backend-[a-z0-9.-]+\.run\.app", url):
        raise SystemExit("Unexpected service URL.")
    with httpx2.Client(base_url=url, follow_redirects=False, trust_env=False, timeout=310) as client:
        check(client, saved=args.saved)


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.SubprocessError):
        sys.exit("Check the isolated gcloud login, service and local sample files.")
    except (httpx2.HTTPError, ValueError):
        sys.exit("Cloud request or response validation failed. Check service logs.")
