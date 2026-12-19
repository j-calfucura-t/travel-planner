# Build plan — travel planning platform

Source of truth for requirements: `docs/assignment/` (candidate-guide.md → prd.md → openAPI.json).
This file is the *how*. Decisions get their own ADR in `docs/decisions/`. Ambiguities go to `docs/assumptions.md`.

## Goal and grading lens

Backend-guarantees exam. Every PRD story must be implemented and demonstrable at a thin level;
depth goes into the guarantees below. Code volume, layers and UI polish earn nothing.

| Guarantee | Stories | Depth |
|---|---|---|
| Booking lifecycle: idempotency, no app-level duplicates, unknown outcome, reconciliation | US-07, US-08 | Deep (centerpiece) |
| No silently lost edits (optimistic concurrency) | US-06 | Deep |
| Permissions on REST, status stream, downloads and MCP tools | US-02, US-12 | Deep |
| Documents never falsely "ready"; snapshot of a point in time | US-09, US-10 | Deep |
| Contract-faithful provider mock with fault injection | Guide, OpenAPI | Deep |
| Money (Decimal, USD), budget buckets, freshness (estimate vs confirmed, validUntil) | US-03, US-05 | Medium |
| Search ranking, assistant grounding evals | US-03, US-11 | Medium |
| UI, presence, cloud deploy | US-04 | Thin |

## Architecture (modular monolith + separate mock)

```
docker compose
  postgres       one server; databases: app, provider (+ app_test, provider_test under profile `test`)
  provider-mock  FastAPI, own process + own DB; implements openAPI.json under /v1; /_control outside /v1
  migrate        one-shot `alembic upgrade head`; api and worker wait for it to complete
  api            FastAPI: REST + SSE + MCP server (/mcp) + assistant endpoint
  worker         same image (python -m app.worker): booking sweep + document jobs + file reconcile
  frontend       nginx serving the Vite build; proxies /api same-origin (buffering off for SSE)
volumes: pgdata, documents (shared by api [read] and worker [write])
```

Stack: Python 3.12, uv, FastAPI, SQLAlchemy 2 (**sync**, psycopg 3), Alembic, Pydantic v2,
pydantic-settings, httpx, `mcp` (FastMCP), `google-genai` (Gemini free tier) behind an `LLMClient`
interface, itsdangerous (cookie signing), pytest, openapi-core, ruff, mypy.
Test DB: compose Postgres on tmpfs (no testcontainers). Documents: self-contained HTML (no PDF library).

**Sync vs async (ADR):** sync SQLAlchemy everywhere — plain `def` endpoints, a plain worker loop,
real threads in concurrency tests. Only the SSE generator and MCP tools are async; they call services
via `anyio.to_thread.run_sync`. Mixing styles is the bigger time risk.

### Backend modules (`app/`)
- `auth` — seeded test identities (organizer, editor, viewer, outsider). Dev "log in as" sets an
  HttpOnly signed session cookie (EventSource and `<a download>` cannot send headers). Mutations
  require SameSite=Strict cookie + a custom header (CSRF). MCP uses a short-lived bearer token.
- `trips` — trip: ordered destinations each with its own date window, **travelers (1–20)**,
  **home origin**, budget (USD), `version`. Members + roles; member management (add / change role /
  remove; creator is the single organizer). `require_trip_role(trip_id, min_role)` in `deps.py`.
- `itinerary` — items holding an offer snapshot (estimate), ordering. Writes bump the trip `version`
  (one version for trip fields + itinerary; booking/document state is outside it). Checks: overlap,
  missing info, expired quote, travelers mismatch with trip, item outside its destination window.
  Removing an item with a pending/unknown/confirmed booking → 409 with explanation (booking stays visible).
- `pricing` — pure functions: itemized totals, budget buckets (see design 7), budget comparison.
- `providers` — the only HTTP client to the provider: timeouts, contract models, money formatting,
  `exclude_none` bodies, retries (GETs; POST /bookings only with same key + body on 429/503),
  Retry-After, correlation id, maps responses to domain outcomes.
- `search` — trip-scoped; calls provider search, normalizes complete / partial / empty / failed,
  exposes searchedAt + validUntil, deterministic ranking (design 10). **No cache.**
- `bookings` — persisted state machine, attempts + events (append-only), sweep-based reconciler.
- `documents` — jobs, snapshot, local-FS storage on the shared volume, file/reference reconciler.
- `events` — `trip_events` outbox table + SSE endpoint (design 4).
- `assistant` — MCP server (read-only tools) + MCP client agent loop + `llm/{base,gemini,fake}.py`.
- `worker.py` — one loop: booking sweep, document jobs, document file reconcile. Each is
  `SELECT … FOR UPDATE SKIP LOCKED` on its own table; no generic queue, no heartbeats.

## Core designs (each becomes an ADR)

1. **Optimistic concurrency** — writes carry `expected_version`; mismatch → 409 with current state;
   UI shows what changed, user reloads and reapplies. No merge.

2. **Booking flow**
   - Review: `GET /offers/{id}` fresh; user explicitly confirms the shown revision + price.
     If only `validUntil`/revision changed (price, schedule, travelers, availability identical) the new
     revision is accepted without asking again (see assumptions); any other change needs confirmation.
   - **No app-level duplicates:** partial unique index — at most one attempt per itinerary item with
     status in (`requesting`, `pending`, `unknown`, `confirmed`). A second request (double click,
     second editor) returns the existing attempt.
   - Insert `booking_attempt` with status `requesting`, `clientReference` = `tp-<uuid>` (unique beyond the
     app DB's lifetime, since the mock keeps references forever) and a UUID Idempotency-Key; the exact
     request body is persisted. Commit **before** the HTTP call. The call is made synchronously by the
     api request with a short timeout.
   - Outcome mapping:

     | Provider response | Attempt status | Next step |
     |---|---|---|
     | 201 / 200 | `pending` / `confirmed` / `failed` (+ failure) | pending → sweep polls |
     | 409 OFFER_CHANGED | `rejected_changed` | show new terms; re-confirm = new intent (new key + reference) |
     | 409 OFFER_UNAVAILABLE | `rejected_unavailable` | choose another option |
     | 404 (offer gone) | `rejected_unavailable` | choose another option |
     | 409 IDEMPOTENCY_CONFLICT / REFERENCE_CONFLICT | (unchanged) | GET by-reference and adopt the existing booking; log as bug |
     | 429 / 503 | `not_accepted` (contract: no booking created) | auto-retry same key + body honoring Retry-After / backoff; user can retry |
     | 400 / 401 | `failed_request` | not retried; diagnostic logged (config/bug) |
     | timeout, connection drop, 500/502/504, malformed body | `unknown` | sweep reconciles |

   - **Sweep** (worker, `next_check_at` + backoff): picks `unknown`, `pending`, `not_accepted` (auto-retry)
     and **`requesting` older than 2× the HTTP timeout** (api died mid-call).
     `unknown`/stale `requesting` → `GET /bookings/by-reference/{ref}` first (mandatory: keys expire after
     7 days, references never do); 404 → replay POST with same key + identical body. Replay 409
     OFFER_CHANGED/UNAVAILABLE proves the key was never accepted → `rejected_*`.
     After N attempts → `unresolved` (still "uncertain", never failed/success) with a "check again" action.
   - Accepted offer snapshot and price immutable; booked price shown, never the live price.
   - Every status change appends a `booking_events` row and a `trip_events` row in the same transaction.

3. **Documents** — on request, snapshot (trip, itinerary, booking statuses, generated_at, version) taken in
   one transaction and stored on the job; `snapshot_hash` = sha256 of canonical snapshot JSON.
   Dedupe: an identical `snapshot_hash` with an active or ready job returns that job (not keyed on version:
   booking changes don't bump it). States: `queued` → `running` → `ready` | `failed`.
   Worker (lease via `locked_until`, 60 s) renders HTML into `documents/.tmp/` (same filesystem), fsync,
   sha256, atomic rename to `documents/<trip>/<job>.html`, then marks `ready` with path + hash in one
   transaction. Download re-checks hash; mismatch/missing → `failed` + regenerate offer.
   Reconciler: ready-but-missing/hash-mismatch → failed; orphan files and stale tmp files removed.
   Expired lease → retried (max attempts). Old documents never overwritten. Retry = new job.

4. **Status updates** — state changes append to `trip_events(id bigserial, trip_id, kind, ref_id, created_at)`
   in the same transaction (api or worker). SSE handler polls that table every ~1 s from `Last-Event-ID`,
   re-checks membership each tick (revoked user → stream closed), sends heartbeat comments, stops on
   shutdown flag. Events are hints; on (re)connect the client refetches full state.
   `uvicorn --timeout-graceful-shutdown` set so open streams don't block shutdown.

5. **Authorization** — one dependency shared by REST, SSE, downloads and MCP; nonmembers get 404.
   MCP uses a short-lived read-only token minted for the acting user; a trip id alone grants nothing.
   Permission matrix test is generated from the route table + MCP tool list so new routes can't skip it.

6. **Assistant** — manual tool loop (we control auth token, logging, step cap, error surfacing).
   Tools: `list_my_trips`, `get_trip`, `get_itinerary_and_budget`, `search_options`, `get_offer`.
   No mutating tools (test asserts the tool list). Gemini behind `LLMClient`; `fake` provider for
   deterministic tests and demo fallback. Flat tool schemas, converted for Gemini (no
   `additionalProperties`, `$ref`, unions). FastMCP streamable HTTP mounted in FastAPI with
   `stateless_http=True, json_response=True`, session manager wired into the app lifespan.
   Provider text (offer descriptions) is untrusted input to the model; impact bounded by read-only tools.

7. **Money** — `Decimal` + `NUMERIC(12,2)`; provider amounts parsed strictly against the contract pattern
   and always serialized with `:.2f` after quantize (never `str(Decimal)`). Sums of 2dp amounts are exact;
   derived values (budget %, per-person split) use ROUND_HALF_UP to 2dp; documented.
   **Budget buckets:** confirmed (booked price) · at risk (pending / unknown / unresolved, booked price) ·
   estimate (unbooked items, last quote, flagged when expired). Failed / rejected excluded.
   Budget comparison shows confirmed and worst case (confirmed + at risk + estimate).

8. **Diagnostics** — structured JSON logs (stdlib logging formatter) with request/correlation id propagated
   to provider calls; provider `requestId` stored on booking attempts; `booking_events` audit trail.

9. **Ops** — `/healthz`, `/readyz` (DB + migrations at head); migrations only via the `migrate` service;
   graceful SIGTERM in worker (finish current item or release lease); data in named volumes.

10. **Search ranking** — deterministic: fits destination window → price ≤ remaining budget (worst case)
    → no schedule conflict with current itinerary → price ascending. Pure function, unit-tested; the
    reason for each rank is returned so UI and assistant can explain it.

## Provider mock
- Implements every operation, status code and rule in openAPI.json: validity (`now >= validUntil` rejected),
  revisions, atomic compare, idempotency resolved **before** terms, reference uniqueness, terminal states
  never reverse, persistence across restarts.
- Duplicate prevention via DB unique constraints on (caller, idempotency_key) and (caller, client_reference);
  IntegrityError → replay existing record. No in-memory locks.
- Pending outcomes resolved lazily on read: stored `resolve_at` + `final_status`, applied with
  `UPDATE … WHERE status='pending'`; follows the controllable clock, restart-safe, no background task.
- ≥2 configured caller tokens so caller scoping (404 across callers, independent keys) is testable.
- Contract-shaped errors everywhere: validation → 400 BAD_REQUEST (override FastAPI's 422), missing/invalid
  token → 401 (not HTTPBearer's 403), unknown route / 405 in `Error` shape; all with `requestId`.
- Request models `extra="forbid"`; responses omit (never null) `failure` unless failed and `origin` for
  non-transport offers.
- Search date fit compares destination-local dates in the offer's own offset.
- Fixtures: ≥3 suppliers, all three categories, documented destinations/origins, 2030 dates, controllable clock.
- `/_control` (outside `/v1`, own token, enabled only with `MOCK_CONTROL_ENABLED=true`): set clock,
  per-supplier fail / slow / rate-limit, change price/availability of an offer, booking outcome
  (pending → confirmed/failed after N s), **commit-then-drop-response**, reset.
- Own DB created with `metadata.create_all` (it's a mock; app migrations are Alembic only).
- Contract tests validate responses against `docs/assignment/openAPI.json` (openapi-core).

## Testing priorities
Integration tests run against the **real mock over HTTP** (live uvicorn fixture or compose service), faults
driven via `/_control` — never respx stubs for the provider.
1. Contract hash unchanged; mock responses validate against the schema; mock error shapes; money format;
   client never sends nulls/extra fields; caller scoping with two tokens; expiry at exactly `validUntil`.
2. Concurrent itinerary edits (real threads) → exactly one wins, other gets 409.
3. Concurrent booking requests for the same item through the **app** → one attempt, one provider booking.
4. Lost response → unknown → reconciled to the real outcome; never presented as success before that.
   Stale `requesting` (simulated crash) → reconciled.
5. Outcome mapping table, row by row (429/503 → not_accepted, not unknown; conflicts adopt existing booking);
   OFFER_CHANGED / OFFER_UNAVAILABLE flows; partial booking (one confirmed, one failed) both visible.
6. Search complete / partial / empty / failed / rate-limited; ranking.
7. Document worker crash mid-generation → never "ready" without file; retry works; old docs unchanged after
   edits; dedupe by snapshot hash; tampered file detected on download.
8. Permissions matrix: every endpoint + SSE + download + every MCP tool × {organizer, editor, viewer, outsider};
   SSE stream closes after membership revoked.
9. Pricing: totals, rounding, budget buckets, budget comparison.
10. Assistant evals (`tests/evals/cases.yaml`): each case has expected tool calls and a grounding check
    (every amount and offer id in the answer appears in tool results; "no suitable option" when none).
    Deterministic run with fake LLM in `make check`; model run with Gemini via `make test-llm`
    (`-m llm`, throttled, free tier); report pass rate, tool calls, tokens.
Each critical test must be seen failing without the fix at least once.

## Schedule (2 days, ~10 h each)
**Day 1** — skeleton, compose, Makefile, CI-less `make check` (1h) · provider mock + contract tests (3h) ·
auth/trips/members/itinerary/pricing + concurrency test (2.5h) · provider client + search (1h) ·
bookings + sweep + tests 3–5 (2.5h).
**Day 2** — documents (1.5h) · trip_events + SSE (1h) · MCP + Gemini assistant + evals (2.5h) ·
frontend: log-in-as, trips list, trip page with tabs plan+budget / search / bookings / documents /
assistant, TS types generated from the app's OpenAPI (2.5h) · permissions matrix (1h) ·
freeze: README, architecture.md, `make demo-*`, ai-usage.md, clean `docker compose up` run (1.5h).
**If a third day exists** — presentation from `docs/decisions/` + diagrams + failure demos.
Otherwise the `make demo-*` scripts are the walkthrough.

## Cut order if behind
UI polish → SSE (fallback: polling + refetch) → ranking explanations → breadth of LLM evals.
**Never cut:** booking reconciliation, app-level duplicate prevention, optimistic concurrency,
permissions tests, atomic documents.
**Not built:** search cache (freshness risk, no grading benefit), PDF rendering.

## Accepted limitations (document in README)
No live presence or merge; simplified schedule rules; exact destination matching; local FS storage
(single host; object storage proposed for deployment); deployment proposed not provisioned;
HTML documents only; Gemini free tier rate limits and data usage terms; unresolved bookings after N
reconcile attempts need a manual "check again".
