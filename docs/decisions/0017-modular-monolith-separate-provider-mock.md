# 0017 — Modular monolith, with the provider mock as a separate process

- Status: accepted
- Date: 2026-12-20

## Context
The candidate guide says "a modular monolith and microservices are equally valid" and that the mock "does not dictate your application's deployment boundaries", while grading "clear responsibilities … without unnecessary coupling" and "reproducible startup". The core guarantees (booking attempt committed before the provider call, document ready only with its file and hash, an outbox event in the same transaction as each change) are transactions across trips, itinerary, bookings, documents and events. The provider is an external HTTP dependency defined by `openAPI.json`.

## Decision
One Python package `app/` with a module per area (`auth`, `trips`, `itinerary`, `pricing`, `providers`, `search`, `bookings`, `documents`, `events`, `assistant`), each split into `api` / `service` / `models` / `schemas`; `pricing` is pure functions. It runs as two processes from one image (`api`, and `worker` via `python -m app.worker`) on one Postgres database. The provider mock is a separate app (`provider_mock/`) with its own process and database, reached only over HTTP through `app/providers/`.

## Alternatives considered
- **Microservices (bookings, documents, assistant as services)** — the guarantees above would need a saga or distributed outbox across service databases, plus more deploy, auth and contract surface, for one team and no independent scaling need.
- **Mock inside the app process (in-memory fake or mounted router)** — tempting to call directly, which would hide real HTTP failures (timeouts, lost responses, 429/503) that the booking and search guarantees must survive; a separate process forces the real client path.
- **Monolith without a separate worker** (background tasks in the API process) — work dies with a request or a restart; a worker with leased sweeps (ADR 0011) recovers after crashes.

## Consequences
- Guarantees: cross-module guarantees are single database transactions; the app can only see the provider as the contract shows it; `api` and `worker` scale and restart independently.
- Limitations: module boundaries inside `app/` are by convention and review, not enforced by imports (only app ↔ mock is enforced); one database is a shared failure domain; splitting a module out later needs an outbox for its events.
- Verified by: `test_packages_do_not_import_each_other`, `test_agent_reaches_the_app_only_through_mcp`, `test_contract_file_hash_unchanged`, `test_control_is_not_mounted_when_disabled`; `make demo-all` (failures injected via the mock's `/_control`, observed through the app's public API).
