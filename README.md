# Invoice extraction

Extract invoice headers and line items from PDFs and images. The Python API reads native PDF text or uses OCR, calls a text model through OpenRouter, and checks the extracted fields against the document and its arithmetic. A React frontend displays the source evidence and flags invoices for review.

[Watch the invoice extraction demo on YouTube](https://youtu.be/-5XGGIMh5fU)

[Architecture and measured results](docs/architecture.md) explains why two invoices can score 100 and receive different decisions. Run `make explain-routing` after setup to see the policy in action.

## Run locally

Run the commands from the repository root. Use `make help` for a summary. On first use, create your local settings file and set `OPENROUTER_API_KEY` in it. Extraction sends invoice content to the model provider and can incur charges. Use fictional invoices for testing.

```sh
cp -n .env.example .env
```

For development, install Make, Python 3.12, uv, Node.js 22.12+ with npm, Poppler, and Tesseract with English language data. Then run:

```sh
make setup-app
make start
```

Open [the local app](http://127.0.0.1:5173). The first command installs locked dependencies for both services. The second starts the API and frontend together in one terminal. Press Ctrl+C to stop them.

## Extract an invoice from the command line

For a file-to-JSON workflow, install Make, Python 3.12, uv, Poppler and Tesseract with English data, and set your OpenRouter key in `.env` as above. From the repository root, try the included synthetic invoice:

```sh
make setup
make extract INPUT=research/tests/fixtures/raw/clean-us-clean-simple.pdf
```

The CLI writes `outputs/clean-us-clean-simple.json`. Use `INPUT="path/to/your invoice.pdf"` for your own document or `OUTPUT=another-directory` to choose a destination. Extraction makes a paid model request. Add `VISION=1` to allow one additional image request when the routing policy calls for it.

## Run with Docker Compose

With Docker Compose v2, Make, Python 3 and the local settings file above, choose a mode. Both serve the app at [localhost:8080](http://127.0.0.1:8080) and continue running after the terminal closes.

| Goal | Command |
| --- | --- |
| Extract a file in stateless mode | `make containers-up` |
| Start with PostgreSQL, sign-in and saved history | `make containers-saved` |
| Create the first workspace and login after starting saved mode | `make containers-user` |
| Verify the running app and OCR without a paid model call | `make containers-smoke` |
| Stop the app | `make containers-down` |
| Stop the saved-mode database | `make db-down` |

Saved mode uses loopback port 55432 for PostgreSQL and stores original files under the ignored `.local-data/originals/` in this checkout. Docker keeps PostgreSQL in a volume named for the checkout. The stop commands preserve both. If another app occupies the default ports, use `make containers-saved APP_PORT=18080 INVOICE_DB_PORT=55433` on first setup. Use the chosen app port for subsequent app starts and smoke checks.

Each checkout gets its own Docker project and database volume by default. To keep a stable Docker identity across directory renames, set `STACK_NAME` before first use and reuse that value.

For an existing installation with saved data, keep its `.env.db`. To reuse the earlier public Docker stack, export `STACK_NAME=invoice-public` and set `ORIGINALS_DIR` to the directory containing your existing originals. For an existing non-Docker installation, set `INVOICE_STORAGE_DIR` to its previous originals directory. Fresh installations create their own storage automatically.

## Check and explore

After `make setup-app`, these commands run without provider credentials.

| Goal | Command |
| --- | --- |
| Check Python and frontend code style | `make lint` |
| Run backend, research and tooling tests and build the frontend | `make check` |
| Test saved uploads, tenant isolation and migrations in temporary PostgreSQL | `make test-db` (requires `initdb` and `pg_ctl` on PATH) |
| Replay accept, vision and review decisions on synthetic cases | `make explain-routing` |

For API and CLI examples, UI development, and benchmark scoring, see the [backend guide](backend/README.md), [frontend guide](frontend/README.md), and [research guide](research/README.md).

## Preview an existing GCP deployment

Run `make setup` to install the backend dependencies. Select a gcloud login with access to the deployed services, then run:

```sh
export GOOGLE_CLOUD_PROJECT="your-project-id"
make smoke-cloud-saved
make forward-cloud
```

The smoke check verifies service health and saved-mode access controls. The forwarder opens the [private preview](http://127.0.0.1:8181) until you press Ctrl+C. For a new deployment, follow the project, image, database and secret prerequisites in the [Terraform setup guide](infra/terraform/README.md).
