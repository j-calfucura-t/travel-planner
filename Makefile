export PATH := $(HOME)/.local/bin:$(PATH)

.PHONY: help up down db logs reset lint format type test test-llm check mock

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

test-llm: ## Model-backed evals (needs GEMINI_API_KEY)
	uv run pytest -m llm

check: lint type test ## Everything that must pass before claiming done

mock: db ## Run the provider mock locally on :4010 with reload
	uv run uvicorn provider_mock.main:create_app --factory --reload --port 4010
