# Invoice backend

Install uv, Poppler and Tesseract with English data. On macOS use
`brew install uv poppler tesseract`. Run these commands from the repository root. Make uses `backend/.venv` automatically, even when the root environment is active.

```sh
make setup
make test-backend
```

Set `OPENROUTER_API_KEY` in the environment or the ignored root `.env`. The CLI and API share the extraction pipeline. Neither depends on the frontend or research package.

## Container image

Use `make build-backend IMAGE_TAG=demo` to build `invoice-backend:demo`. Uvicorn listens on port 8000. The image includes the CLI and database migrations. Its health check calls `/health/ready`. See [container operations](../README.md#run-with-docker-compose) for configuration and persistence.

## Run the API

```sh
make start-backend
```

Open [interactive docs](http://127.0.0.1:8000/docs) or [OpenAPI](http://127.0.0.1:8000/openapi.json). Use `make start-backend VISION=1` to allow image fallback. Configure the model when starting the service. Clients cannot override either setting.

| Route | Response |
| --- | --- |
| `GET /health/live` | Process availability |
| `GET /health/ready` | Local tool and configuration checks without calling the provider |
| `POST /v1/extractions` | One multipart `file` returns the same extraction JSON as the CLI |
| `POST /v1/session` | Sign in with username and password in saved mode |
| `GET /v1/session` | Restore the current identity or identify stateless mode |
| `DELETE /v1/session` | Revoke the session and expire the cookie |
| `POST /v1/invoices` | Store one upload with a session and an Idempotency-Key |
| `GET /v1/invoices` | Filter by status, vendor or number (`q`), UTC `from_date` and `to_date`, cursor and limit |
| `GET /v1/invoices/{invoice_id}` | Read the extraction, optional original metadata and ordered attempts |
| `GET /v1/invoices/{invoice_id}/original` | Download the file or request `?preview=true&page=1` for a PNG and `X-Page-Count` |

This example makes a paid request from the repository root.

```sh
curl --fail-with-body -F 'file=@research/tests/fixtures/raw/clean-us-clean-simple.pdf' \
  http://127.0.0.1:8000/v1/extractions
```

A review result is HTTP 200 with `needs_review: true`. Use the `X-Request-ID` header to correlate structured stdout events. Error bodies include `code`, `message` and `request_id`. Expect 400 for invalid multipart requests, 413 for oversized files, 415 for unsupported signatures, 422 for failed extraction, 502 for provider failure and 503 for missing configuration or capacity.

The local API requires Content-Length, accepts one file up to 20 MiB and allows two active uploads per worker. It clears temporary files after processing. Saved mode keeps a private original for each new invoice. The stateless extraction endpoint has no authentication or duplicate protection. Repeating a request can incur another charge. Keep this service on loopback.

## PostgreSQL

See the [database guide](migrations/README.md) for Docker Compose, Alembic migrations and `make test-db`. The saved-upload service claims an idempotency key, records verification snapshots and writes the result atomically. Follow the [saved workspace setup](../README.md#run-with-docker-compose). For the API alone use `make start-backend INVOICE_MODE=saved`. Browser writes require the configured Origin. The default `APP_ORIGIN` is `http://127.0.0.1:5173`. Saved mode rejects the stateless endpoint. Run `make test-db` to exercise saved uploads using a real PDF, temporary PostgreSQL and simulated model responses.

## Code layout

All application paths below are relative to `src/invoices/`.

| Path | Responsibility |
| --- | --- |
| `api/main.py` | FastAPI routes, request IDs, capacity and errors |
| `api/auth.py`, `api/history.py` | Sign-in, session scope and tenant-scoped reads |
| `services/sessions.py`, `create_user.py` | Account provisioning, password verification and token lifecycle |
| `api/contracts.py` | Typed HTTP response and OpenAPI schema |
| `api/service.py` | Temporary files and provider usage events |
| `services/uploads.py` | Idempotent upload workflow, provider usage and score snapshots |
| `persistence/` | Database connection, relational schema and tenant-scoped repository |
| `cli.py` | Batch processing and atomic file writes |
| `pipeline.py`, `ingestion.py` | Page reading, OCR and extraction flow |
| `openrouter.py`, `provider.py`, `vision.py` | Provider adapter, transport and bounded repairs |
| `extraction.py`, `validation.py`, `evidence.py`, `routing.py` | Typed candidates, checks and review decisions |

The sibling `backend/tests/` directory contains offline tests. Use `make test-backend` for quick feedback and `make check` for the full suite and browser build.

## Run the CLI

Run `make extract INPUT=/path/to/invoice.pdf` to write JSON to `outputs/`. Set `VISION=1` to allow one eligible image fallback. Both routes can incur provider charges.
