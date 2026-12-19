export PATH := $(HOME)/.local/bin:$(PATH)

.PHONY: help up down db logs reset lint format type test test-llm check mock migrate revision api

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

check: lint type test ## Everything that must pass before claiming done

mock: db ## Run the provider mock locally on :4010 with reload
	uv run uvicorn provider_mock.main:create_app --factory --reload --port 4010

migrate: db ## Apply app migrations to the local dev database
	APP_DATABASE_URL=$${APP_DATABASE_URL:-postgresql+psycopg://travel:travel@localhost:5433/app} uv run alembic upgrade head

revision: db ## New app migration from model changes: make revision m="add x"
	@test -n "$(m)" || (echo 'usage: make revision m="message"' && exit 1)
	APP_DATABASE_URL=$${APP_DATABASE_URL:-postgresql+psycopg://travel:travel@localhost:5433/app} uv run alembic revision --autogenerate -m "$(m)"

api: migrate ## Run the API locally on :8000 with reload (reads APP_* from the environment or .env)
	uv run uvicorn app.main:create_app --factory --reload --port 8000
