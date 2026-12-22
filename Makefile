.DEFAULT_GOAL := help
.PHONY: help test check smoke
help:
	@echo "make setup-app / start          Install dependencies / start the local API and UI"
	@echo "make build / containers-up     Build both images / run the stateless app in Docker"
	@echo "make containers-saved          Start Docker with PostgreSQL and saved invoices"
	@echo "make containers-user           Create a workspace and login in saved mode"
	@echo "make containers-smoke          Check the running Docker app and OCR"
	@echo "make containers-down / db-down Stop app / database and preserve saved data"
	@echo "make test / check              Run backend tests / also build the frontend"

test: test-backend

check: test build-frontend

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
	uv sync --no-active --project backend --locked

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
IMAGE_TAG ?= public-dev
export IMAGE_TAG
ORIGINALS_DIR ?= $(HOME)/.local/share/invoice-extraction-public/originals
APP_COMPOSE = docker compose -f infra/local/app.yaml
SAVED_COMPOSE = HOST_UID=$$(id -u) HOST_GID=$$(id -g) ORIGINALS_DIR="$(ORIGINALS_DIR)" $(APP_COMPOSE) --env-file .env.db -f infra/local/saved.yaml

build: build-backend build-frontend-image

build-backend:
	docker build --tag invoice-backend:$(IMAGE_TAG) backend

build-frontend-image:
	docker build --tag invoice-frontend:$(IMAGE_TAG) frontend

containers-up:
	@$(APP_COMPOSE) up -d --build --wait
	@python3 scripts/smoke.py --port 8080 --mode local

containers-saved: db-up
	@mkdir -p -m 700 "$(ORIGINALS_DIR)"
ifneq ($(SKIP_BUILD),1)
	@$(SAVED_COMPOSE) build
endif
	@$(SAVED_COMPOSE) run --rm --no-deps backend alembic upgrade head
	@$(SAVED_COMPOSE) up -d --no-build --wait
	@python3 scripts/smoke.py --port 8080 --mode saved

containers-user:
	@$(APP_COMPOSE) exec backend python -m invoices.create_user

containers-smoke:
	@python3 scripts/smoke.py --port 8080
	@$(APP_COMPOSE) exec -T backend python - < scripts/check_container.py

containers-down:
	@$(APP_COMPOSE) down
