"""Loopback-only preview of the two IAM-protected Cloud Run services."""
import re
import subprocess
import sys
from contextlib import asynccontextmanager

import httpx2
import uvicorn
from fastapi import FastAPI, Request, Response

from smoke_cloud import gcloud

PORT = 8181
HOST = f"127.0.0.1:{PORT}"
ORIGIN = f"http://{HOST}"
MAX_UPLOAD = 20 * 1024**2 + 65536


def service_url(name):
    url = gcloud("run", "services", "describe", f"invoice-{name}",
                 "--region=us-central1", "--format=value(status.url)")
    if not re.fullmatch(rf"https://invoice-{name}-[a-z0-9-]+(?:\.a)?\.run\.app", url):
        raise SystemExit("Unexpected Cloud Run endpoint.")
    return url


def preview(frontend, backend, token, transport=None):
    @asynccontextmanager
    async def lifespan(app):
        async with httpx2.AsyncClient(transport=transport, follow_redirects=False,
                                      trust_env=False, timeout=310) as client:
            for url in (frontend + "/", backend + "/health/ready"):
                if (await client.get(url)).status_code not in (401, 403):
                    raise RuntimeError("Expected anonymous denial. Check Cloud Run IAM.")
            client.headers["Authorization"] = f"Bearer {token}"
            page = await client.get(frontend + "/")
            ready = await client.get(backend + "/health/ready")
            if page.status_code != 200 or b'id="root"' not in page.content:
                raise RuntimeError("Authenticated frontend unavailable.")
            if ready.status_code != 200 or ready.json() != {"status": "ready"}:
                raise RuntimeError("Authenticated backend unavailable.")
            app.state.client = client
            print(f"Private preview ready at {ORIGIN}. Stop with Ctrl+C.", flush=True)
            yield

    app = FastAPI(openapi_url=None, lifespan=lifespan)

    @app.api_route("/{path:path}", methods=["GET", "POST", "DELETE"])
    async def forward(request: Request, path: str):
        headers = request.headers
        if (headers.getlist("host") != [HOST] or
                headers.get("sec-fetch-site", "none") not in ("none", "same-origin") or
                headers.getlist("origin") not in ([], [ORIGIN])):
            return Response(status_code=403)

        outgoing = {"Authorization": f"Bearer {token}"}
        body = None
        target = backend
        if request.method in ("POST", "DELETE"):
            if headers.getlist("origin") != [ORIGIN]:
                return Response(status_code=403)
            outgoing["Origin"] = ORIGIN
            if request.method == "DELETE":
                if path != "v1/session":
                    return Response(status_code=404)
            else:
                if path not in ("v1/session", "v1/extractions", "v1/invoices"):
                    return Response(status_code=404)
                login = path == "v1/session"
                size = headers.get("content-length", "")
                if not re.fullmatch(r"[0-9]{1,8}", size) or int(size) > (4096 if login else MAX_UPLOAD):
                    return Response(status_code=413)
                mime = headers.get("content-type", "")
                expected = "application/json" if login else "multipart/form-data"
                if mime.split(";")[0].strip().lower() != expected:
                    return Response(status_code=415)
                outgoing["Content-Type"] = mime
                if path == "v1/invoices" and "idempotency-key" in headers:
                    outgoing["Idempotency-Key"] = headers["idempotency-key"]
                body = await request.body()
                if len(body) != int(size):
                    return Response(status_code=400)
        elif path == "" or re.fullmatch(r"assets/[a-zA-Z0-9_-]+\.(js|css)", path):
            target = frontend
        elif path not in ("health/live", "health/ready", "v1/session", "v1/invoices") and not re.fullmatch(
            r"v1/invoices/[0-9a-f-]{36}(/original)?", path
        ):
            return Response(status_code=404)

        # Never merge the shared HTTP client's cookie jar into a browser request.
        session = request.cookies.get("invoice_cloud_session", "")
        if path.startswith("v1/") and re.fullmatch(r"[A-Za-z0-9_-]{20,128}", session):
            outgoing["Cookie"] = f"invoice_session={session}"
        upstream = httpx2.Request(request.method, f"{target}/{path}", headers=outgoing,
                                  params=request.query_params.multi_items(), content=body)
        try:
            result = await app.state.client.send(upstream)
        except httpx2.HTTPError:
            return Response(status_code=502)
        if 300 <= result.status_code < 400:
            return Response(status_code=502)
        response = Response(result.content, status_code=result.status_code, headers={
            "Content-Type": result.headers.get("content-type", "application/octet-stream"),
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
        })
        for name in ("content-disposition", "x-page-count", "x-request-id"):
            if name in result.headers:
                response.headers[name] = result.headers[name]
        if path == "v1/session" and result.is_success:
            if request.method == "POST":
                value = result.cookies.get("invoice_session")
                if not value or not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", value):
                    return Response(status_code=502)
                response.set_cookie("invoice_cloud_session", value, path="/v1", httponly=True,
                                    samesite="strict")
            elif request.method == "DELETE":
                response.delete_cookie("invoice_cloud_session", path="/v1")
        return response

    return app


if __name__ == "__main__":
    try:
        web, api = service_url("frontend"), service_url("backend")
        identity = gcloud("auth", "print-identity-token")
        if not identity:
            sys.exit("No identity token returned.")
        uvicorn.run(preview(web, api, identity), host="127.0.0.1", port=PORT,
                    proxy_headers=False, access_log=False)
    except (OSError, subprocess.SubprocessError):
        sys.exit("Check both Cloud Run deployments and the isolated gcloud login.")
