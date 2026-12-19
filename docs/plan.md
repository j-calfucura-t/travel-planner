# Build plan — travel planning platform

Source of truth for requirements: `docs/assignment/` (candidate-guide.md → prd.md → openAPI.json).
This file is the *how*. Decisions get their own ADR in `docs/decisions/`.

## Goal and grading lens

Backend-guarantees exam. Every PRD story must be implemented and demonstrable at a thin level;
depth goes into the guarantees below. Code volume, layers and UI polish earn nothing.

| Guarantee | Stories | Depth |
|---|---|---|
| Booking lifecycle: idempotency, unknown outcome, reconciliation | US-07, US-08 | Deep (centerpiece) |
| No silently lost edits (optimistic concurrency) | US-06 | Deep |
| Permissions on REST, status stream and MCP tools | US-02, US-12 | Deep |
| Documents never falsely "ready"; snapshot of a point in time | US-09, US-10 | Deep |
| Contract-faithful provider mock with fault injection | Guide, OpenAPI | Deep |
| Money (Decimal, USD) and freshness (estimate vs confirmed, validUntil) | US-03, US-05 | Medium |
| Search relevance, UI, presence, cloud deploy | US-03, US-04 | Thin |

## Architecture (modular monolith + separate mock)

```
docker compose
  postgres       one server, two databases: app, provider
  provider-mock  FastAPI, own process + own DB; implements openAPI.json; /_control/* outside contract
  api            FastAPI: REST + SSE + MCP server (/mcp) + assistant endpoint
  worker         same codebase (python -m app.worker): booking reconciler + document jobs
  frontend       Vite + React + TS + TanStack Query (static build)
```

Stack: Python 3.12, uv, FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, httpx, `mcp` (FastMCP),
`google-genai` (Gemini free tier) behind an `LLMClient` interface, reportlab (PDF),
pytest, testcontainers or compose Postgres, schemathesis/openapi-core, ruff, mypy.

### Backend modules (`app/`)
- `auth` — seeded test identities (organizer, editor, viewer, outsider); dev login issues signed token.
- `trips` — trips, destinations, dates, budget, members + roles; `require_trip_role(trip_id, min_role)`.
- `itinerary` — items holding an offer snapshot (estimate), ordering, `version` column for optimistic locking; schedule checks (overlap, missing info, expired price).
- `pricing` — pure functions: itemized totals, estimate vs confirmed, budget comparison.
- `providers` — the only HTTP client to the provider: timeouts, GET retries honoring Retry-After, correlation id, maps errors to domain errors.
- `search` — calls provider search, normalizes complete / partial / empty / failed, short TTL cache, exposes searchedAt + validUntil.
- `bookings` — persisted state machine, attempts + events (append-only), reconciler.
- `documents` — generation jobs, snapshot, storage interface (local FS), file/reference reconciler.
- `jobs` — Postgres queue: `SELECT … FOR UPDATE SKIP LOCKED`, leases, heartbeats, retries.
- `events` — SSE per trip; events are hints, clients refetch state.
- `assistant` — MCP server (read-only tools) + MCP client agent loop + `llm/{base,gemini,fake}.py`.

## Core designs (each becomes an ADR)

1. **Optimistic concurrency** — writes carry `expected_version`; mismatch → 409 with current state; UI shows what changed, user reloads and reapplies. No merge.
2. **Booking flow**
   - Review: `GET /offers/{id}` fresh; user explicitly confirms the shown revision + price.
   - Insert `booking_attempt` (clientReference + Idempotency-Key generated and persisted) with status `requesting`; commit **before** the HTTP call.
   - Map outcome: 201/200 → pending | confirmed | failed; 409 OFFER_CHANGED → `rejected_changed` (show new terms, re-confirm = new intent, new key + new reference); 409 OFFER_UNAVAILABLE → `rejected_unavailable`; timeout / connection drop / 5xx after send → `unknown`.
   - Reconciler: `unknown` → `GET /bookings/by-reference/{ref}`; 404 → replay POST with same key + identical body (dedupes or is rejected, never duplicates); `pending` → poll until terminal.
   - Accepted offer snapshot and price immutable; booked price shown, never the live price.
3. **Documents** — job stores snapshot (trip data + itinerary version + generated_at); worker renders to temp file, fsync, sha256, atomic rename, then marks `ready` with path + hash in one transaction. Reconciler: ready-but-missing/hash-mismatch → failed + regenerate; orphan files cleaned. Unique active job per (trip, version). Expired lease → retried. Old documents never overwritten.
4. **Status updates** — SSE per trip, authorized on subscribe; on (re)connect the client refetches full state.
5. **Authorization** — one dependency shared by REST, SSE and MCP; MCP uses a short-lived read-only token minted for the acting user; a trip id alone grants nothing.
6. **Assistant** — manual tool loop (we control auth token, logging, step cap, error surfacing). Tools: `list_my_trips`, `get_trip`, `get_itinerary_and_budget`, `search_options`, `get_offer`. No mutating tools. Gemini behind `LLMClient`; `fake` provider for deterministic tests and demo fallback. Simple flat tool schemas (Gemini supports a JSON Schema subset).
7. **Money** — `Decimal` + `NUMERIC(12,2)`; provider amounts already 2dp so sums are exact; derived values (budget %, per-person split) use ROUND_HALF_UP to 2dp; documented.
8. **Diagnostics** — structured JSON logs with request/correlation id propagated to provider calls; provider `requestId` stored on booking attempts; `booking_events` audit trail.
9. **Ops** — `/healthz`, `/readyz` (DB + migrations), graceful SIGTERM in worker (finish or release lease), data in named volumes.

## Provider mock
- Implements every operation, status code and rule in openAPI.json (validity, revisions, atomic compare, idempotency scoped to token, reference uniqueness, terminal states never reverse, persistence across restarts).
- Fixtures: ≥3 suppliers, all three categories, documented destinations/origins, 2030 dates, controllable clock.
- `/_control`: set clock, per-supplier fail / slow / rate-limit, change price/availability of an offer, booking outcome (pending → confirmed/failed after N s), **commit-then-drop-response**, reset.
- Contract tests validate responses against `docs/assignment/openAPI.json`.

## Testing priorities
1. Contract hash unchanged; mock responses validate against the schema.
2. Concurrent itinerary edits → exactly one wins, other gets 409.
3. Concurrent identical booking requests → one provider booking.
4. Lost response → unknown → reconciled to the real outcome; never presented as success before that.
5. OFFER_CHANGED / OFFER_UNAVAILABLE flows; partial booking (one confirmed, one failed) both visible.
6. Search complete / partial / empty / failed / rate-limited.
7. Document worker crash mid-generation → never "ready" without file; retry works; old docs unchanged after edits.
8. Permissions matrix: every endpoint + SSE + every MCP tool × {organizer, editor, viewer, outsider}.
9. Pricing: totals, rounding, budget comparison.
10. Assistant: deterministic (fake LLM, permissions, no mutating tools, schema conversion) vs model-based (`pytest -m llm`, Gemini, throttled, cost: free tier).
Each critical test must be seen failing without the fix at least once.

## Schedule
**Day 1** — skeleton + harness (1h) · provider mock (3h) · auth/trips/roles/itinerary/pricing (3h) · provider client, search, bookings + reconciler (3h) · tests 2–5.
**Day 2** — documents (2.5h) · SSE + frontend (2.5h) · MCP + Gemini assistant + evals (3h) · permissions matrix (1.5h) · freeze: README, architecture.md, `make demo-*`, ai-usage.md, clean `docker compose up` run (2h).
**Day 3** — presentation from `docs/decisions/` + diagrams + failure demos.

## Cut order if behind
UI polish → SSE (fallback: polling + refetch) → search cache → breadth of LLM evals.
**Never cut:** booking reconciliation, optimistic concurrency, permissions tests, atomic documents.

## Accepted limitations (document in README)
No live presence or merge; simplified schedule rules; exact destination matching; local FS storage; deployment proposed not provisioned; Gemini free tier rate limits and data usage terms.
