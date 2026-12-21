# Travel Planner

[![CI](https://github.com/j-calfucura-t/travel-planner/actions/workflows/ci.yml/badge.svg)](https://github.com/j-calfucura-t/travel-planner/actions/workflows/ci.yml)

A group trip planner built for the take-home in [docs/assignment/](docs/assignment/). Organizers create a trip
and share it; editors search a simulated travel provider, build the itinerary and book; everyone
sees the budget, booking outcomes and generated trip documents, and can ask a read-only
assistant about the trip. The provider is a separate mock service that implements the supplied
[OpenAPI contract](docs/assignment/openAPI.json) (left unchanged). The app reaches it only over HTTP.

The design has one rule: **never show an outcome the system has not seen.** A booking whose
answer was lost is `unknown` and gets reconciled; it is never shown as failed or as booked. A
search where a supplier failed is `partial` and names the supplier. A document is `ready` only
once its file is written and hashed. A stale edit is refused with the current state.

- **Stack:** Python 3.12 (uv), FastAPI, PostgreSQL 16, SQLAlchemy 2 (sync), Alembic, Pydantic v2, httpx, `mcp`,
  `google-genai`; React + TypeScript + TanStack Query behind nginx. Everything runs with
  `docker compose`.
- **Architecture (shape, flows, decisions and alternatives, failure model):** [docs/architecture.md](docs/architecture.md).
- **Decisions:** [docs/decisions/](docs/decisions/README.md) (19 ADRs).
- **Assumptions and contract ambiguities:** [docs/assumptions.md](docs/assumptions.md).
- **Every PRD acceptance criterion and the tests, demos and evals that prove it:** [docs/prd-evidence.md](docs/prd-evidence.md).
- **How AI was used, and the development harness:** [docs/ai-usage.md](docs/ai-usage.md).

## Contents

- [Quick start](#quick-start)
- [Main workflow walkthrough](#main-workflow-walkthrough)
- [What runs](#what-runs)
- [Checks and tests](#checks-and-tests)
- [Evaluations](#evaluations)
- [Failure scenarios](#failure-scenarios)
- [Guarantees and where they are proven](#guarantees-and-where-they-are-proven)
- [Configuration](#configuration)
- [Proposed deployment](#proposed-deployment)
- [Known limitations](#known-limitations)
- [Repository layout](#repository-layout)
- [Development harness](#development-harness)

## Quick start

You need:
- Docker with Compose v2, to run the stack;
- `make`;
- [uv](https://docs.astral.sh/uv/), for the checks and demos on the host. uv installs Python 3.12 itself.

Node is optional: without it, `make` runs the frontend tooling in a `node:22-slim` container.

```sh
cp .env.example .env          # demo defaults; nothing in it is a real secret
docker compose up --build     # or `make up` to run it in the background
```

Open **http://localhost:8080** and log in as one of the seeded test identities.

| Identity | Meant for |
|---|---|
| **ana** | organizer: creates trips and adds members |
| **ben** | editor, once ana adds him to a trip |
| **cai** | viewer, once ana adds them to a trip |
| **dev** | someone who is not on the trip |

Roles are per trip, not global. Login is a "log in as" picker
(`APP_DEV_LOGIN_ENABLED=true`). There is no custom identity system, as the assignment allows.

By default the assistant uses a deterministic stand-in model (`APP_LLM_PROVIDER=fake`), so the
whole app works without an API key. To use Gemini, set `APP_LLM_PROVIDER=gemini` and
`GEMINI_API_KEY=...` in `.env`, then restart the `api` container.

Data lives in Docker volumes and survives restarts. `make down` stops the stack and keeps the data; `make reset`
deletes it.

## Main workflow walkthrough

The sample provider data covers **Lisbon, Porto and Madrid**, with transport from **London,
Lisbon and Porto**, all dated **2030-06-10 to 2030-06-16** (see
[catalog.json](provider_mock/fixtures/catalog.json)). A trip that shows everything:

1. **Create the trip (ana).**
   - Origin London; travelers 2; budget 2500.00 USD.
   - Lisbon 2030-06-10 → 06-13, then Porto 06-13 → 06-16.
   - Invalid input (dates out of order, no destination, a negative budget) shows field errors, and nothing is saved.
2. **Share it (ana, Members tab).** Add ben as editor and cai as viewer. Log in as cai in another
   browser: the controls that change things are gone. Calling the API directly is refused too (403).
3. **Search (ben, Search tab).**
   - Pick a category and a destination; results are ranked against the trip's dates, budget and current plan, each with its reasons.
   - The page says these are quotes, not bookings, and shows a status: `complete`, `partial` (with the failing supplier named), `empty` or `failed` (with the reason and when to retry).
4. **Build the plan (ben, Plan & budget tab).**
   - Add options, remove them and reorder them.
   - The plan flags schedule conflicts, missing information and expired quotes.
   - The budget separates *confirmed* spend, *unresolved bookings (at risk)* and estimates.
   - Every save sends the version on screen. If someone else saved first, you get their version back with a 409 and nothing is overwritten.
5. **Book (ben, Bookings tab).**
   - Review shows the current terms. If the price or revision changed since the option was added, you must confirm the new terms first.
   - The attempt goes `requesting` → `confirmed` (or `pending`, `failed`, `rejected_*`, `unknown` …). Status updates arrive over server-sent events, without reloading.
   - An `unknown` booking is reconciled by the worker. If it stays uncertain after `APP_BOOKING_MAX_CHECKS` checks it becomes `unresolved`, and **Check again** asks the provider once more.
6. **Generate the document (ben, Documents tab).**
   - The document is a snapshot of the trip at request time.
   - It goes `queued` → `running` → `ready`, and the download is checked against its hash.
   - cai can download it; dev gets 404.
7. **Ask the assistant (anyone on the trip, Assistant tab).**
   - Try "What is still unbooked and how much budget is left?"
   - The answer lists the read-only tools it used. Prices and offer ids it quotes must come from tool results.
   - It cannot book or edit anything.

The failure scenarios below are scripted versions of what goes wrong along this path.

## What runs

`docker compose up` starts these services (host ports are set in `.env`):

| Service | Port | What it is |
|---|---|---|
| `frontend` | 8080 | nginx serving the React build; proxies `/api` on the same origin, with SSE unbuffered |
| `api` | 8000 | FastAPI: REST, SSE (`/api/trips/{id}/events`), the assistant endpoint, and the read-only MCP server at `/mcp` |
| `worker` | — | Same image, `python -m app.worker`: booking reconciliation and retries, document generation, file integrity checks |
| `migrate` | — | One-shot `alembic upgrade head`; `api` and `worker` wait for it |
| `provider-mock` | 4010 | The provider: the contract under `/v1`, plus the token-guarded fault plane `/_control` (tests and demos only) |
| `postgres` | 5433 | One server with separate databases: `app`, `provider`, and `app_test` / `provider_test` |

The app and the mock share no code and no database. `/mcp` is not exposed through nginx: the
assistant reaches it inside the stack with a short-lived bearer token minted for the asking
user.

## Checks and tests

```sh
make check    # ruff lint + format, mypy --strict, pytest (unit + integration), frontend tsc + vitest + build
```

[CI](.github/workflows/ci.yml) runs the same checks on every push and pull request, in three jobs: backend (`make lint type test`), frontend (`make frontend-check`), and a full-stack job that follows the quick start (`cp .env.example .env`, `docker compose up`) and then runs `make smoke-frontend` and `make demo-all`. The Gemini evals are not run in CI because they need an API key.

`make check` starts Postgres if needed. Integration tests run against real Postgres, a real mock
process and a real app server; nothing is mocked inside the app.

| Folder | What it covers |
|---|---|
| `tests/provider_mock/` | The mock against the contract: offers, quotes and expiry, idempotency, references, faults, error shapes |
| `tests/contract/` | Responses validated against `openAPI.json`; the contract file's sha256 is pinned |
| `tests/providers/` | The app's provider client: outcome mapping, timeouts, malformed responses, Retry-After |
| `tests/auth/`, `tests/trips/`, `tests/security/` | Sessions and CSRF; trips and members; the route matrix (every trip route, nonmember 404, below-role 403) |
| `tests/itinerary/`, `tests/pricing/` | Versioned writes and 409s; pure budget, conflict and expiry rules |
| `tests/bookings/` | Attempt committed before the provider call, one active attempt per item, the state machine, reconciliation, append-only history |
| `tests/search/` | Ranking and reasons; complete, partial, empty and failed results |
| `tests/documents/` | Snapshot, generation, crash before and after publishing, verified downloads, the file reconciler |
| `tests/events/` | Event per change, commit order, SSE resume, revoked access |
| `tests/assistant/` | MCP tools and authorization, the tool loop, token checks |
| `tests/scenarios/` | The seven failure demos, run in-process |
| `tests/evals/` | Assistant evals: the fake model runs in `make check`; Gemini is marked `llm` |
| `tests/frontend/` | The app's OpenAPI snapshot that the frontend types come from has not drifted |
| `frontend/src/**/*.test.ts(x)` | Components and API client (vitest + Testing Library) |

Not part of `make check`:

- `make smoke-frontend`: six smoke tests through nginx against the compose stack (the app and its assets
  are served, the session cookie and CSRF header work through the proxy, `/mcp` is not exposed,
  SSE events arrive unbuffered). It stops only the services it started.
- `make test-llm`: the assistant evals on Gemini (see below).
- `make demo-all`: the failure scenarios against the compose stack (see below).

## Evaluations

**Search (deterministic, in `make check`).**
- `tests/search/test_ranking.py` checks ranking as a pure function:
  - order is fit, then budget, then conflicts, then price;
  - unavailable offers come last, and ties break by offer id;
  - every result has reasons, including the exact over-budget amount.
- `tests/search/test_search_api.py` checks, against the mock:
  - the query is built from the trip;
  - results report their freshness;
  - partial, empty, failed and rate-limited states;
  - results are labelled quotes, not bookings.
- The `supplier-down` demo shows the same behaviour on the full stack.

**Assistant.** There are seven cases in [tests/evals/cases.py](tests/evals/cases.py):
- an activity that fits the trip's dates (must search);
- a hotel within the budget (must search);
- the current price and availability of a given offer (must look it up and quote the right price);
- nothing suitable, because every Lisbon activity is unavailable (must say so, not invent one);
- the provider's search is down (must say it failed, not "no options");
- a request to book (refused: the assistant is read-only);
- a trip the user cannot access (must not reveal it).

Every case also checks that:
- every price and offer id in the answer appears in a tool result (grounding, [tests/evals/grounding.py](tests/evals/grounding.py));
- nothing was booked or changed.

| | Fake model | Gemini |
|---|---|---|
| Command | part of `make check` | `make test-llm` |
| Needs | nothing | `GEMINI_API_KEY` in `.env` (`APP_GEMINI_MODEL`, default `gemini-3.5-flash-lite`) |
| Deterministic | yes | no: model output varies between runs |
| Cost | none | about 25k input and 2k output tokens per full run; free tier: $0, but Google may use free-tier prompts |
| Time | seconds | about 1–2 minutes (calls are spaced by `EVAL_THROTTLE_SECONDS=10` to stay under free-tier rate limits) |
| Output | pass/fail | pass rate, tools called, tokens and time per case, saved to `var/evals/<model>-last-run.json` |

The last Gemini run (2026-12-19) passed 7/7. One case had to be rerun after a transient 503 from Google.

## Failure scenarios

Each demo injects a failure through the provider mock's `/_control` plane, drives the app only
through its public API (through nginx, as the seeded test identities), prints every step as
*action / expected / observed*, and exits non-zero if anything differs. `make demo-<name>`
starts the compose stack if needed (copy `.env.example` to `.env` first) and leaves it
running; `make demo-all` runs them all. The same scenario code runs as an automated test in
`tests/scenarios/` (part of `make check`), where one worker pass stands in for the worker.

| Demo | What it shows | Command | PRD |
|---|---|---|---|
| Lost response | The provider commits a booking and the connection drops before the answer. The attempt is `unknown` (not failed, not booked) and counted at risk in the budget; the worker reconciles it by client reference to `confirmed`; the provider holds exactly one booking. | `make demo-lost-response` | US-08 |
| No duplicates | Five simultaneous "Book" requests for one option create one attempt (one 201, the others get the same attempt back) and one provider booking. With the provider busy (429) the attempt is `not_accepted`, nothing booked; the worker retries the identical request with the same Idempotency-Key until it is `confirmed`, still one booking. | `make demo-no-duplicates` | US-08 |
| Price change | The price rises after the option was added: review flags it and asks for confirmation; booking at the old terms is `rejected_changed` with nothing booked; booking the confirmed new terms gives `confirmed` at the new price with the accepted offer stored; a later provider price change leaves the booked price and the budget's confirmed total unchanged. An option that became unavailable is not bookable, and forcing it gives `rejected_unavailable`. | `make demo-price-change` | US-07, US-05 |
| Edit conflict | Two editors open the same plan version; the second save is refused with 409 `VERSION_CONFLICT` and the current plan (the first editor's change in it), changing nothing; reapplying on the current version succeeds, both changes are kept and the version moved once per saved change. A stale trip edit is refused the same way. | `make demo-edit-conflict` | US-06 |
| Permissions | A viewer reads the trip, plan, bookings and documents, downloads a document and asks the assistant, but adding an item, booking, generating a document and renaming the trip are 403, and nothing changes. A nonmember gets 404 on the trip, plan, event stream, document download, assistant and writes, the same answer as a trip id that does not exist, and the trip is not in their list. Not logged in: 401; `/mcp` without a token: 401 (reached on the API at :8000, since nginx does not expose `/mcp`; set `DEMO_MCP_URL` to change it). | `make demo-permissions` | US-02, US-12 |
| Supplier down | One supplier fails: the search is `partial`, a warning names that supplier and the other suppliers' results are still shown; a supplier past the provider's time budget is reported the same way (`PROVIDER_TIMEOUT`). When the whole provider is rate-limited or down, the search is `failed` with the reason (and `retry_after` for 429), never an empty "no options" list. Once the faults clear, the search is complete again. | `make demo-supplier-down` | US-03 |
| Document recovery | With the worker stopped, a requested document stays `queued` (download 409 `DOCUMENT_NOT_READY`) and asking again returns the same document. When the worker is back it becomes `ready` and the download matches the recorded sha256. A file damaged on disk afterwards is refused (409 `DOCUMENT_DAMAGED`), the document is marked `failed` with the reason, and asking again generates a new, intact one. The stack run stops and restarts the `worker` container and changes the file inside it. A worker killed mid-generation is covered by the crash tests in `tests/documents/test_generation.py` (`test_crash_before_publish_leaves_no_ready_document`, `test_crash_after_publish_before_commit_is_not_ready_then_retried`), not by this demo. | `make demo-document-recovery` | US-09, US-10 |

Each run creates a new trip; `make reset` empties the compose databases. Terminal recordings
of all seven runs are in [docs/demo/](docs/demo/README.md) (`asciinema play docs/demo/<name>.cast`).

## Guarantees and where they are proven

The main guarantees are below. For every PRD acceptance criterion, with its evidence and the known gaps, see [docs/prd-evidence.md](docs/prd-evidence.md).

| Guarantee | How | Proof |
|---|---|---|
| A booking is never claimed before the provider reports it | Before the provider is called, the attempt (client reference and Idempotency-Key) is committed. A timeout, a lost response or an answer outside the contract (such as a 500) becomes `unknown`; a 429 or 503, which the contract says created nothing, is `not_accepted` and retried later. The worker reconciles by reference, then replays the same key with the identical body. If the outcome is still uncertain after N checks, the attempt is `unresolved`, never `failed`. | `test_attempt_is_committed_before_provider_call`, `test_lost_response_is_unknown_never_confirmed`, `test_unknown_becomes_unresolved_never_failed_and_check_again_resolves_it`; `demo-lost-response` · [ADR 0008](docs/decisions/0008-booking-state-machine-and-reconciliation.md) |
| No duplicate bookings | One active attempt per item: the item row is locked. Retries reuse the key and the body. | `test_concurrent_requests_same_item_one_attempt_one_provider_booking`, `test_not_accepted_is_retried_with_same_key`; `demo-no-duplicates` · [ADR 0010](docs/decisions/0010-one-active-attempt-per-item.md) |
| You book the terms you saw | The booking request carries the reviewed revision and price. A change gives `rejected_changed`. The accepted offer is stored and never updated. | `test_review_flags_price_change`, `test_confirmed_booking_keeps_accepted_snapshot_and_price`; `demo-price-change` |
| Booking, document and event history is append-only | Database triggers reject UPDATE and DELETE; status is the latest event. | `test_attempts_and_events_reject_update_and_delete`, `test_document_history_rejects_update_and_delete`, `test_trip_events_reject_update_and_delete` · [ADR 0009](docs/decisions/0009-append-only-booking-history.md) |
| No silently lost edits | Every itinerary or trip write carries `expected_version`. A mismatch is 409 with the current state, and nothing is saved. | `test_add_item_stale_version_409_saves_nothing`, `test_concurrent_adds_same_version_one_wins`; `demo-edit-conflict` · [ADR 0005](docs/decisions/0005-single-trip-version.md) |
| Access is checked on every surface | One dependency, `require_trip_role`, is shared by REST, SSE, downloads and MCP tools. Nonmembers get 404, and roles below the required one get 403. A matrix test enumerates every trip route and every MCP tool. | `test_permission_matrix`, `test_mcp_permission_matrix`, `test_nonmember_and_missing_trip_are_indistinguishable`, `test_stream_closes_when_member_is_removed`; `demo-permissions` · [ADR 0007](docs/decisions/0007-single-authorization-dependency.md) |
| The assistant cannot change anything | MCP exposes five read-only tools. The assistant has no write path. | `test_mcp_tools_are_exactly_the_read_only_set`; eval case `book_request` · [ADR 0015](docs/decisions/0015-assistant-mcp-tool-loop.md) |
| A document is `ready` only when its file is | The worker writes the file under a per-attempt name, hashes it, links it into place (never overwriting) and records path and hash in the same transaction. Downloads re-verify the hash. | `test_crash_before_publish_leaves_no_ready_document`, `test_crash_after_publish_before_commit_is_not_ready_then_retried`, `test_publish_never_overwrites_an_existing_file`; `demo-document-recovery` · [ADR 0013](docs/decisions/0013-documents-snapshot-worker-publish.md) |
| Provider failures are shown, not hidden | Search always answers with `complete`, `partial`, `empty` or `failed`, plus the reason and the failing supplier. | `test_partial_search_reports_warnings`; `demo-supplier-down` · [ADR 0012](docs/decisions/0012-search-live-ranked-status.md) |
| Money is exact | `Decimal` in Python and `NUMERIC(12,2)` in Postgres; whole cents only; USD only. | `test_estimates_sum_exactly_in_decimal`, `test_rejects_amounts_that_are_not_whole_cents` |
| Status updates arrive in commit order | Each change writes a trip event in the same transaction, under a per-trip lock. SSE streams them, and clients resume with `Last-Event-ID`. | `test_event_ids_commit_in_order_per_trip` · [ADR 0014](docs/decisions/0014-trip-events-outbox-sse.md) |
| The contract is untouched | The sha256 of `openAPI.json` is pinned. | `test_contract_file_hash_unchanged` |

## Configuration

All configuration comes from environment variables. [.env.example](.env.example) documents
every one, with demo defaults. The ones that matter most:

| Variable | Default | Notes |
|---|---|---|
| `APP_SESSION_SECRET` | demo value | Signs session cookies and MCP tokens; required. Without dev login the app refuses to start unless it is a private value of 32+ characters |
| `PROVIDER_BASE_URL`, `PROVIDER_TOKEN` | the mock | The only way the app reaches the provider |
| `PROVIDER_CONNECT_TIMEOUT_SECONDS`, `PROVIDER_READ_TIMEOUT_SECONDS` | 2, 5 | A timeout on a booking call means `unknown` |
| `APP_BOOKING_MAX_CHECKS` | 8 | Reconciliation checks before `unresolved` |
| `APP_LLM_PROVIDER`, `GEMINI_API_KEY`, `APP_GEMINI_MODEL` | `fake`, empty, `gemini-3.5-flash-lite` | Assistant model |
| `APP_DEV_LOGIN_ENABLED`, `MOCK_CONTROL_ENABLED` | true (compose) | "Log in as" (and the user list it needs) and the fault plane; both off outside demos |
| `APP_COOKIE_SECURE` | false | true behind HTTPS; required when dev login is off |

The failure demos also read `DEMO_API_URL`, `DEMO_CONTROL_URL`, `DEMO_CONTROL_TOKEN` and
`DEMO_MCP_URL`; their defaults match the compose stack.

## Proposed deployment

This is proposed, not provisioned. The compose stack already has the production shape: one
application image run three ways (api, worker, migrate), a static frontend and Postgres.

- **Compute.** Run the app image on a container platform (for example Cloud Run, ECS or Kubernetes):
  - the `api` as a service;
  - the `worker` as an always-on service;
  - `migrate` as a one-shot job before each rollout.

  The API is stateless: sessions are signed cookies, and SSE streams read `trip_events` from Postgres, so any replica can serve any stream. Several workers are safe, because sweeps lease rows with `SKIP LOCKED` ([ADR 0011](docs/decisions/0011-worker-loop-with-leases.md)).
- **Frontend.** Serve the static build from a CDN or bucket. Keep a single origin by routing
  `/api/*` to the API at the load balancer. That keeps `SameSite=Strict` cookies and the CSRF
  header simple. The `/api/trips/*/events` route needs response buffering off and long timeouts.
- **Database.** Managed PostgreSQL 16 with automated backups and point-in-time recovery, for
  the application database only.
- **Documents.** Move them from the shared local volume to object storage (S3 or GCS). Keep the same
  publish rule: write under a unique per-attempt key, verify the hash, then record key and hash
  in one transaction, and never overwrite. That needs a small storage adapter, which isn't built.
- **Provider.** Point `PROVIDER_BASE_URL` and `PROVIDER_TOKEN` at the real provider. Don't deploy
  the mock, or deploy it with `MOCK_CONTROL_ENABLED=false`.
- **Security.**
  - TLS at the load balancer, with `APP_COOKIE_SECURE=true`.
  - `APP_DEV_LOGIN_ENABLED=false`, and an OIDC identity provider in place of the test identities.
  - Secrets (`APP_SESSION_SECRET`, `PROVIDER_TOKEN`, `GEMINI_API_KEY`) in a secret manager.
  - `/mcp` stays internal: the API reaches it via `APP_MCP_URL`, and it isn't routed publicly.
  - A paid Gemini tier, so prompts aren't used for training and rate limits are predictable.
- **Operations.**
  - Logs already carry provider request ids.
  - Add alerts for attempts reaching `unresolved`, documents reaching `failed`, and worker lease expiries.

## Known limitations

- **Sample data:** three destinations, matched by exact name, and one week in 2030. Schedule
  rules are simplified (see the rules in `app/itinerary/checks.py`).
- **Collaboration:** there's no live presence or merge. Other people's changes arrive as events and the
  screen refetches. A conflicting save is refused, and the user reapplies it on the new version.
- **Bookings:** an attempt still uncertain after `APP_BOOKING_MAX_CHECKS` becomes `unresolved` and
  waits for someone to press **Check again**. There's no cancellation; the contract says none is required.
- **Documents:** HTML only, no PDF. Stored on a local volume, so single host as deployed by compose.
- **Assistant:**
  - Stateless: the browser sends the last 20 turns.
  - The free Gemini tier has tight rate limits, and Google may use free-tier prompts.
  - Model evals vary from run to run.
- **Scale:** no pagination, and `trip_events` is never pruned. SSE polls Postgres every second per
  stream; that's fine at this size, and `LISTEN/NOTIFY` would be the next step.
- **Frontend testing:** component tests (vitest) and smoke tests through nginx only. There are no
  browser end-to-end tests.
- **Security hardening not done** (from the security review): sessions are stateless, so logout
  does not revoke a stolen cookie before its 12-hour expiry (removal from a trip still takes
  effect at once); there is no rate limiting, including on the assistant, where each question
  costs a model call. Adding members needs the user list, which exists only with dev login; a
  deployment would look people up through its identity provider.

## Repository layout

```
app/                 the application (modular monolith): one package per module
  <module>/          api.py (routes) · service.py (logic, transactions) · models.py · schemas.py
  providers/         the only code that talks to the provider (HTTP client, outcome mapping)
  pricing/           pure budget functions, no IO
  assistant/         MCP server, tool loop, model adapters (fake, Gemini)
  worker.py          booking reconciliation, document generation, file checks
provider_mock/       the provider mock: separate app and database, imports nothing from app/
migrations/          Alembic migrations for the app database
frontend/            React + TypeScript SPA and its nginx config
scripts/demo/        the failure scenarios (make demo-*)
tests/               mirrors the modules; see "Checks and tests"
docs/                assignment (unchanged), plan, assumptions, decisions (ADRs), AI usage
.claude/             the development harness (see below)
```

## Development harness

This was built with Claude Code. The harness is committed: [CLAUDE.md](CLAUDE.md) (project rules
and invariants), `.claude/settings.json` (permissions; it denies edits to `openAPI.json` and reads
of `.env`; a ruff hook runs after each edit), slash commands for `/new-module`, `/verify`, `/adr`
and `/failure-scenario`, and two review subagents (contract, security).
[docs/ai-usage.md](docs/ai-usage.md) explains how to use it, what it needs, and how AI output
was verified.
