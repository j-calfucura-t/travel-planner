export PATH := $(HOME)/.local/bin:$(PATH)

.PHONY: help up down db logs reset lint format type test test-llm check mock migrate revision api \
	openapi frontend-install frontend-check frontend-dev smoke-frontend demo-all

# Failure demos (README "Failure scenarios"): make demo-<name> runs scripts/demo/<name>.py
DEMOS = lost-response no-duplicates price-change edit-conflict permissions supplier-down document-recovery

# Node runs locally when npm is on PATH, otherwise in a node:22 container (ADR 0016).
# Both use frontend/node_modules (a glibc image, so it also works with a local Linux Node).
ifeq ($(shell command -v npm 2>/dev/null),)
NPM = docker run --rm -u $$(id -u):$$(id -g) -e HOME=/tmp -e npm_config_update_notifier=false \
	-v $(CURDIR)/frontend:/app -w /app node:22-slim npm
else
NPM = cd frontend && npm
endif

help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "%-12s %s\n", $$1, $$2}'

up: ## Build and start the full stack
	docker compose up --build -d

down: ## Stop the stack (keeps volumes)
	docker compose down

reset: ## Stop the stack and delete all data volumes
	docker compose down -v

db: ## Start only Postgres and wait until healthy
	docker compose up -d --wait postgres

logs: ## Follow logs
	docker compose logs -f

lint: ## Ruff lint + format check
	uv run ruff check .
	uv run ruff format --check .

format: ## Apply ruff formatting and safe fixes
	uv run ruff format .
	uv run ruff check --fix .

type: ## mypy (strict)
	uv run mypy

test: db ## Unit + integration tests (starts Postgres)
	uv run pytest

test-llm: ## Assistant evals on Gemini (needs GEMINI_API_KEY; 7 cases, throttled by EVAL_THROTTLE_SECONDS=10)
	uv run pytest -m llm

check: lint type test frontend-check ## Everything that must pass before claiming done

mock: db ## Run the provider mock locally on :4010 with reload
	uv run uvicorn provider_mock.main:create_app --factory --reload --port 4010

migrate: db ## Apply app migrations to the local dev database
	APP_DATABASE_URL=$${APP_DATABASE_URL:-postgresql+psycopg://travel:travel@localhost:5433/app} uv run alembic upgrade head

revision: db ## New app migration from model changes: make revision m="add x"
	@test -n "$(m)" || (echo 'usage: make revision m="message"' && exit 1)
	APP_DATABASE_URL=$${APP_DATABASE_URL:-postgresql+psycopg://travel:travel@localhost:5433/app} uv run alembic revision --autogenerate -m "$(m)"

api: migrate ## Run the API locally on :8000 with reload (reads APP_* from the environment or .env)
	uv run uvicorn app.main:create_app --factory --reload --port 8000

openapi: ## Write the app's OpenAPI snapshot that the frontend types are generated from
	uv run python -m app.openapi_export

frontend-install: ## Install frontend dependencies from the lockfile
	$(NPM) ci --no-fund --no-audit

frontend-check: ## Frontend types (tsc strict), tests (vitest) and build
	@test -d frontend/node_modules || $(MAKE) frontend-install
	$(NPM) run check

smoke-frontend: ## Smoke tests through nginx against the compose stack (starts it; stops what it started)
	bash scripts/smoke-frontend.sh

frontend-dev: ## Vite dev server on :5173 proxying /api to :8000 (needs local Node; run `make api` too)
	cd frontend && npm install --no-fund --no-audit && npm run dev

demo-all: ## Every failure demo against the compose stack (or one: make demo-lost-response)
	@for demo in $(DEMOS); do $(MAKE) --no-print-directory demo-$$demo || exit 1; done

demo-%: stack-up
	@test -f scripts/demo/$(subst -,_,$*).py || (echo "no demo '$*'; try: $(DEMOS)" && exit 1)
	uv run python -m scripts.demo.$(subst -,_,$*)

stack-up:
	@docker compose up -d --build --wait frontend worker >/dev/null
