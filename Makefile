.DEFAULT_GOAL := help
.PHONY: help test check smoke
help:
	@echo "make extract INPUT=file.pdf        Extract one invoice to JSON (paid model call)"
	@echo "make explain-routing               Replay routing decisions on synthetic invoices"
	@echo "make benchmark-inputs / benchmark  Export a split / score prediction JSON"
	@echo "make lint / test-db                Check source / test temporary PostgreSQL"
	@echo "make forward-cloud                 Preview an existing private Cloud Run deployment"
	@echo "make setup-app / start          Install dependencies / start the local API and UI"
	@echo "make build / containers-up     Build both images / run the stateless app in Docker"
	@echo "make containers-saved          Start Docker with PostgreSQL and saved invoices"
	@echo "make containers-user           Create a workspace and login in saved mode"
	@echo "make containers-smoke          Check the running Docker app and OCR"
	@echo "make containers-down / db-down Stop app / database and preserve saved data"
	@echo "make test / check              Run backend tests / also build the frontend"

test: test-backend test-research

check: test build-frontend test-tools

smoke:
	@python3 scripts/smoke.py

.PHONY: setup extract test-backend
BACKEND = PYTHONPATH=backend/src uv run --no-active --project backend --locked
export INPUT
OUTPUT ?= outputs
export OUTPUT
MODEL ?= google/gemini-3.1-flash-lite
export MODEL

setup:
	uv sync --no-active --project backend --locked --python 3.12

extract:
	@test -n "$$INPUT" || { echo 'Set INPUT to one invoice path' >&2; exit 2; }
	@$(BACKEND) $(if $(wildcard .env),--env-file .env) python -m invoices.cli $(if $(filter 1,$(VISION)),--vision) --output "$$OUTPUT" --model "$$MODEL" -- "$$INPUT"

test-backend:
	@$(BACKEND) python -m unittest discover -s backend/tests -v

.PHONY: setup-app setup-frontend start start-backend start-frontend build-frontend smoke

setup-app: setup setup-frontend

setup-frontend:
	npm --prefix frontend ci --no-audit --no-fund

start:
	@python3 scripts/start.py

start-backend:
	@$(BACKEND) $(if $(wildcard .env),--env-file .env) $(if $(filter saved,$(INVOICE_MODE)),$(DB_ENV)) uvicorn invoices.api.main:app --host 127.0.0.1 --port 8000 --no-access-log

start-frontend:
	@npm --prefix frontend run dev

build-frontend:
	npm --prefix frontend run build

.PHONY: db-init db-up db-down db-migrate db-check
STACK_NAME ?= invoice-public-$(shell pwd -P | cksum | cut -d" " -f1)
export STACK_NAME
DB_COMPOSE = docker compose --env-file .env.db -f infra/local/compose.yaml
DB_ALEMBIC = $(BACKEND) $(if $(wildcard .env.db),--env-file .env.db) alembic -c backend/alembic.ini

db-init:
	@python3 scripts/local_db.py

db-up: db-init
	@$(DB_COMPOSE) up -d --wait postgres

db-down:
	@$(DB_COMPOSE) down

db-migrate:
	@$(DB_ALEMBIC) upgrade head

db-check:
	@$(DB_ALEMBIC) current
	@$(DB_ALEMBIC) check

.PHONY: create-user start-saved
DB_ENV = $(if $(wildcard .env.db),--env-file .env.db)

create-user:
	@$(BACKEND) $(DB_ENV) python -m invoices.create_user

start-saved: export INVOICE_MODE=saved
start-saved: db-check
	@python3 scripts/start.py

.PHONY: build build-backend build-frontend-image containers-up containers-saved containers-user containers-smoke containers-down
IMAGE_TAG ?= $(STACK_NAME)
export IMAGE_TAG
ORIGINALS_DIR ?= $(CURDIR)/.local-data/originals
APP_PORT ?= 8080
export APP_PORT
APP_COMPOSE = docker compose -f infra/local/app.yaml
SAVED_COMPOSE = HOST_UID=$$(id -u) HOST_GID=$$(id -g) ORIGINALS_DIR="$(ORIGINALS_DIR)" $(APP_COMPOSE) --env-file .env.db -f infra/local/saved.yaml

build: build-backend build-frontend-image

build-backend:
	docker build --tag invoice-backend:$(IMAGE_TAG) backend

build-frontend-image:
	docker build --tag invoice-frontend:$(IMAGE_TAG) frontend

containers-up:
	@$(APP_COMPOSE) up -d --build --wait
	@python3 scripts/smoke.py --port "$(APP_PORT)" --mode local

containers-saved: db-up
	@mkdir -p -m 700 "$(ORIGINALS_DIR)"
ifneq ($(SKIP_BUILD),1)
	@$(SAVED_COMPOSE) build
endif
	@$(SAVED_COMPOSE) run --rm --no-deps backend alembic upgrade head
	@$(SAVED_COMPOSE) up -d --no-build --wait
	@python3 scripts/smoke.py --port "$(APP_PORT)" --mode saved

containers-user:
	@$(APP_COMPOSE) exec backend python -m invoices.create_user

containers-smoke:
	@python3 scripts/smoke.py --port "$(APP_PORT)"
	@$(APP_COMPOSE) exec -T backend python - < scripts/check_container.py

containers-down:
	@$(APP_COMPOSE) down

.PHONY: lint test-research test-db test-tools smoke-langfuse
lint:
	@$(BACKEND) ruff check backend scripts research
	@npm --prefix frontend run lint

test-research:
	@PYTHONPATH=research/src uv run --no-active --project backend --locked python -m unittest discover -s research/tests -v

test-db:
	@$(BACKEND) python scripts/test_db.py

test-tools:
	@$(BACKEND) python -m unittest discover -s scripts -p test_smoke_cloud.py
	@$(BACKEND) python -m unittest discover -s scripts -p test_forward_cloud.py
	@python3 -m unittest discover -s scripts -p test_image_footprint.py

smoke-langfuse:
	@$(BACKEND) $(if $(wildcard .env),--env-file .env) python scripts/smoke_langfuse.py

MLFLOW_PYTHON ?= uv run --no-project --python 3.12 --with mlflow==3.18.0 --with pydantic==2.14.4 python
PYTHON ?= uv run --no-active --project backend --locked python
RESEARCH_PYTHON = uv run --no-active --project backend --locked $(if $(wildcard .env),--env-file .env) python
BENCHMARK = $(PYTHON) research/tests/benchmark.py
SPLIT ?= dev

benchmark-inputs:
	@$(BENCHMARK) inputs --split "$(SPLIT)"

benchmark-ingestion:
	@$(PYTHON) research/tests/run_ingestion.py

experiment-ingestion:
	@$(MLFLOW_PYTHON) research/tests/track_ingestion.py

experiment-semantic: test
	@PYTHONPATH=research/src $(MLFLOW_PYTHON) research/tests/compare_semantic.py

semantic-inputs:
	@OMP_NUM_THREADS=4 uv run --python 3.12 --no-project --with mlx-lm==0.32.2 python research/tests/semantic_inputs.py

mlflow-ui:
	@mkdir -p results/local
	@$(MLFLOW_PYTHON) -m mlflow server --backend-store-uri sqlite:///results/local/mlflow.db --host 127.0.0.1 --port 5050 --no-serve-artifacts --default-artifact-root "$(CURDIR)/results/local/artifacts"

benchmark:
	@test -n "$(PREDICTIONS)" || { echo 'Set PREDICTIONS to the saved JSON file' >&2; exit 2; }
	@$(BENCHMARK) score --split "$(SPLIT)" --predictions "$(PREDICTIONS)"

.PHONY: openrouter-inputs score-openrouter
openrouter-inputs:
	@PYTHONPATH=research/src $(RESEARCH_PYTHON) research/tests/openrouter_inputs.py $(MODELS)

score-openrouter: test
	@PYTHONPATH=research/src $(MLFLOW_PYTHON) research/tests/score_hosted.py

.PHONY: paid-inputs score-paid
paid-inputs:
	@PYTHONPATH=research/src $(RESEARCH_PYTHON) research/tests/paid_inputs.py

score-paid: test
	@PYTHONPATH=research/src $(MLFLOW_PYTHON) research/tests/score_hosted.py --paid

.PHONY: paid-dev-inputs score-paid-dev
paid-dev-inputs:
	@PYTHONPATH=research/src $(RESEARCH_PYTHON) research/tests/paid_inputs.py --dev

score-paid-dev: test
	@PYTHONPATH=research/src $(MLFLOW_PYTHON) research/tests/score_hosted.py --paid-dev

.PHONY: prepare-vision vision-inputs score-vision
prepare-vision:
	@XDG_CACHE_HOME="$(CURDIR)/scratch/cache" PYTHONPATH=research/src $(PYTHON) research/tests/vision_inputs.py prepare

vision-inputs:
	@test -f scratch/vision/jobs.json || { echo "Run make prepare-vision first"; exit 1; }
	@PYTHONPATH=research/src $(RESEARCH_PYTHON) research/tests/vision_inputs.py run

score-vision: test
	@PYTHONPATH=research/src $(MLFLOW_PYTHON) research/tests/score_vision.py


.PHONY: calibrate
calibrate:
	@PYTHONPATH=backend/src:backend/tests $(MLFLOW_PYTHON) research/tests/calibrate.py


.PHONY: forward-cloud smoke-cloud smoke-cloud-saved
forward-cloud:
	@$(BACKEND) python scripts/forward_cloud.py

smoke-cloud:
	@$(BACKEND) python scripts/smoke_cloud.py

smoke-cloud-saved:
	@$(BACKEND) python scripts/smoke_cloud.py --saved

.PHONY: explain-routing
explain-routing:
	@PYTHONPATH=backend/src:backend/tests uv run --no-active --project backend --locked python research/tests/show_routing.py
