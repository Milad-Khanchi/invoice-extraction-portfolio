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
