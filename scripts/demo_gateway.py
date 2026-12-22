"""Short-lived browser entry point. Only fixed Cloud Run destinations receive ID tokens."""
import os
import re
import time
from uuid import uuid4

import httpx
import uvicorn
from fastapi import FastAPI, Request, Response

IDENTITY = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity"
PREVIEW = "http://127.0.0.1:8181"
MAX_UPLOAD = 20 * 1024**2 + 65536


def destination(service, url):
    if not re.fullmatch(rf"https://invoice-{service}-[a-z0-9-]+(?:\.a)?\.run\.app", url):
        raise ValueError("Unexpected Cloud Run destination")
    return url


def route(method, path):
    if method == "GET" and (path == "" or re.fullmatch(r"assets/[a-zA-Z0-9_-]+\.(js|css)", path)):
        return "frontend"
    if path == "v1/session" and method in ("GET", "POST", "DELETE"):
        return "backend"
    if path == "v1/invoices" and method in ("GET", "POST"):
        return "backend"
    if method == "GET" and re.fullmatch(r"v1/invoices/[0-9a-f-]{36}(/original)?", path):
        return "backend"
    return None


async def body(request, login):
    limit = 4096 if login else MAX_UPLOAD
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            return None
        data.extend(chunk)
    return bytes(data)


def gateway(env, transport=None):
    app = FastAPI(openapi_url=None, redirect_slashes=False)
    targets = {key: destination(key, env[key.upper() + "_URL"]) for key in ("backend", "frontend")}
    origin = env.get("DEMO_ORIGIN", "")
    if origin:
        destination("demo", origin)
    until = int(env.get("DEMO_UNTIL", "0"))
    cookie = f"__Host-invoice-{until}"

    @app.middleware("http")
    async def protect(request, call_next):
        trace = uuid4().hex
        if not origin or not 0 < until - time.time() <= 3600:
            result = Response(status_code=410)
        elif (request.headers.getlist("host") != [origin[8:]] or
              request.headers.getlist("origin") not in ([], [origin]) or
              request.headers.get("sec-fetch-site", "none") not in ("none", "same-origin")):
            result = Response(status_code=403)
        else:
            try:
                result = await call_next(request)
            except Exception:
                result = Response(status_code=502)
        result.headers.update({
            "Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
            "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
            "X-Demo-Request": trace,
        })
        print(f"invoice-demo request={trace} status={result.status_code}", flush=True)
        return result

    @app.api_route("/{path:path}", methods=["GET", "POST", "DELETE"])
    async def forward(request: Request, path: str):
        service = route(request.method, path)
        if not service:
            return Response(status_code=404)
        login = path == "v1/session"
        headers = {}
        data = None
        session = request.cookies.get(cookie, "")
        if service == "backend" and re.fullmatch(r"[A-Za-z0-9_-]{20,128}", session):
            headers["Cookie"] = f"invoice_session={session}"
        elif service == "backend" and not login:
            return Response(status_code=401)
        if request.method != "GET":
            if request.headers.getlist("origin") != [origin]:
                return Response(status_code=403)
            # The backend trusts the preview origin. Translate only after exact browser validation.
            headers["Origin"] = PREVIEW
        if request.method == "POST":
            mime = request.headers.get("content-type", "")
            if mime.split(";")[0].strip().lower() != ("application/json" if login else "multipart/form-data"):
                return Response(status_code=415)
            data = await body(request, login)
            if data is None:
                return Response(status_code=413)
            headers["Content-Type"] = mime
            if not login and "idempotency-key" in request.headers:
                headers["Idempotency-Key"] = request.headers["idempotency-key"]
        if time.time() >= until:
            return Response(status_code=410)
        target = targets[service]
        async with httpx.AsyncClient(transport=transport, trust_env=False, follow_redirects=False) as client:
            token = await client.get(IDENTITY, params={"audience": target},
                                     headers={"Metadata-Flavor": "Google"}, timeout=4)
            token.raise_for_status()
            headers["Authorization"] = "Bearer " + token.text.strip()
            upstream = await client.request(request.method, f"{target}/{path}", headers=headers,
                                            params=request.query_params.multi_items(), content=data, timeout=310)
        if 300 <= upstream.status_code < 400:
            return Response(status_code=502)
        result = Response(upstream.content, status_code=upstream.status_code)
        for name in ("content-type", "content-disposition", "x-page-count", "x-request-id"):
            if name in upstream.headers:
                result.headers[name] = upstream.headers[name]
        if login and upstream.is_success:
            if request.method == "POST":
                value = upstream.cookies.get("invoice_session", "")
                if not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", value):
                    return Response(status_code=502)
                result.set_cookie(cookie, value, secure=True, httponly=True, samesite="strict",
                                  max_age=max(0, int(until - time.time())))
            elif request.method == "DELETE":
                result.delete_cookie(cookie, secure=True, httponly=True, samesite="strict")
        return result

    return app


if __name__ == "__main__":
    uvicorn.run(gateway(os.environ), host="0.0.0.0", port=int(os.environ["PORT"]),
                proxy_headers=False, access_log=False)
