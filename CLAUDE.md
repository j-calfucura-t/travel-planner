# CLAUDE.md

Travel planning platform take-home. Requirements: `docs/assignment/` (read candidate-guide.md, prd.md, openAPI.json in that order). Build plan: `docs/plan.md`. Decisions: `docs/decisions/`.

## Stack
Python 3.12 (uv), FastAPI, PostgreSQL, SQLAlchemy 2, Alembic, Pydantic v2, httpx, `mcp` (FastMCP), `google-genai` behind `app/assistant/llm/`, pytest, ruff, mypy. Frontend: Vite + React + TS + TanStack Query. Everything runs with `docker compose`.

## Commands
- `make check` — ruff, mypy, unit + integration tests. Run before claiming anything is done.
- `make test` / `make test-llm` (model-backed evals, needs GEMINI_API_KEY, throttled) / `make demo-<scenario>`
- `make migrate` / `make revision m="..."` — Alembic
- `docker compose up --build` — full stack

## Invariants (never violate)
- `docs/assignment/openAPI.json` is never edited. Its sha256 is `9bf9b93e1083a76a373019562e5f3880466fe349b2afc5d1ea1c12f74c291be9`; a test enforces it.
- The app talks to the provider only through `app/providers/` over HTTP. Never import mock code, read the mock DB, or call `/_control` from application code (tests and demo scripts only).
- Money is `Decimal` in Python and `NUMERIC(12,2)` in Postgres. Never `float`. USD only.
- Every trip-scoped endpoint, SSE stream and MCP tool authorizes via `require_trip_role`. Nonmembers get 404, not 403.
- No status claims success before the provider (or worker) actually reported it. Timeouts and lost responses become `unknown`, then reconcile.
- Persist a booking attempt (clientReference + Idempotency-Key) and commit **before** calling the provider. Retries reuse the same key and identical body.
- Booking attempts, booking events and generated documents are append-only. Never update an accepted offer snapshot or overwrite a document file.
- A document is `ready` only after the file is fully written, hashed and atomically renamed, in the same transaction that records path + hash.
- Itinerary writes require `expected_version`; mismatch returns 409 with current state.
- MCP exposes read-only tools only. The assistant never modifies itineraries or requests bookings.
- Configuration comes from environment variables (`.env.example` documents them). No secrets in code.

## Code layout
- `app/<module>/` with `api.py` (routes), `service.py` (logic, transactions), `models.py` (ORM), `schemas.py` (Pydantic). `app/pricing/` is pure functions, no IO.
- `provider_mock/` is a separate app with its own DB and must not import from `app/`.
- Tests mirror modules under `tests/`; contract tests in `tests/contract/`; LLM evals in `tests/evals/` marked `llm`.

## Workflow
- Plan first for any new module or cross-module change; wait for approval before writing code.
- Tests first for every guarantee. Show the test failing before the fix, then passing.
- Keep changes small: one guarantee per commit, message says what guarantee and which test proves it.
- Report real command output. If something was not run or not verified, say so.
- Every significant design choice: create an ADR with `/adr` (never rewrite an accepted ADR; supersede it).
- Contract or PRD ambiguity: add an entry to `docs/assumptions.md`.
- Prefer boring, explicit code over abstractions. No new service, queue or dependency without an ADR.
