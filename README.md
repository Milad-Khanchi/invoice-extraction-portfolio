# Invoice extraction

Extract invoice headers and line items from PDFs and images. The Python API reads native PDF text or uses OCR, calls a text model through OpenRouter, and checks the extracted fields against the document and its arithmetic. A React frontend displays the source evidence and flags invoices for review.

## Run locally

Install Python 3.12, uv, Node.js 22 or later, Poppler and Tesseract with English language data. From the repository root run:

```sh
uv sync --project backend --locked
npm ci --prefix frontend
cp .env.example .env
```

Set your OpenRouter key in the local `.env` file. Uploaded invoice content goes to the configured model provider and extraction can incur charges. Use fictional invoices for testing.

Start the API in one terminal:

```sh
PYTHONPATH=backend/src uv run --project backend --locked --env-file .env uvicorn invoices.api.main:app --host 127.0.0.1 --port 8000
```

In another terminal run `npm --prefix frontend run dev` and open http://127.0.0.1:5173. The default stateless mode processes one invoice per file.

## Check the application

```sh
PYTHONPATH=backend/src uv run --project backend --locked python -m unittest discover -s backend/tests
npm --prefix frontend run build
```

## Cloud infrastructure

See the [Terraform setup and test guide](infra/terraform/README.md) for the Cloud Run services, private networking, IAM and mocked infrastructure tests.

## Run with Docker Compose

Install Docker with Compose v2 and Make. Copy `.env.example` to `.env` on first use and set your model key there. Run `make containers-up` to build and start the stateless app in the background. Open http://127.0.0.1:8080.

For persistent invoice history, run `make containers-saved`, then `make containers-user` to create your first workspace and login. This mode uses PostgreSQL on loopback port 55432 and stores original files in `~/.local/share/invoice-extraction-public/originals`. Stop other local apps using ports 8080 or 55432 before starting this copy.

Use `make containers-smoke` to check the running app and OCR without a model call. Use `make containers-down` to stop the app and `make db-down` to stop its database. Both preserve saved data. Run `make help` for the local development commands.
