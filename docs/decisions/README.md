# Architecture decision records

One file per decision, numbered, never rewritten once accepted (supersede instead). Create with `/adr <title>`.

| # | Title | Status | Summary |
|---|---|---|---|
| 0000 | [Template](0000-template.md) | — | Copy for new ADRs |
| 0001 | [Provider mock design](0001-provider-mock-design.md) | accepted | Own Postgres, offers per party size, DB constraints + row lock, pending resolved on read |
| 0002 | [Fault injection plane](0002-fault-injection-plane.md) | accepted | Token-guarded /_control, stored counted faults, commit-then-drop lost responses |
| 0003 | [Serialize booking requests per key and reference](0003-serialize-booking-requests.md) | accepted | Advisory locks on (caller, key) then (caller, reference): race losers replay; refines 0001 |
| 0004 | [Synchronous SQLAlchemy; async only at the edges](0004-sync-sqlalchemy.md) | accepted | Plain `def` endpoints, one explicit transaction per use case; SSE and MCP call services in a thread |
| 0005 | [Optimistic concurrency on a single trip version](0005-single-trip-version.md) | accepted | One `trips.version` for trip fields + itinerary; conditional UPDATE, 409 with current state |
| 0006 | [Signed cookie session with a CSRF header](0006-cookie-session-csrf.md) | accepted | itsdangerous-signed HttpOnly SameSite=Strict cookie, 12 h; writes need `X-Requested-With` |
| 0007 | [One trip authorization dependency, proven by a route matrix](0007-single-authorization-dependency.md) | accepted | `require_trip_role`: 404 nonmember, 403 below role; matrix test over every `{trip_id}` route |
| 0008 | [Booking state machine, outcome mapping and reconciliation](0008-booking-state-machine-and-reconciliation.md) | accepted | Status moves only on evidence; uncertain attempts: by-reference first, then same-key replay; unresolved, never failed |
| 0009 | [Append-only booking history; status is the latest event](0009-append-only-booking-history.md) | accepted | Triggers reject UPDATE/DELETE on attempts and events; only `booking_work` is mutable |
| 0010 | [One active booking attempt per item, by locking the item row](0010-one-active-attempt-per-item.md) | accepted | Request and removal lock the item row; second request gets the existing attempt |
| 0011 | [One worker process; leased SKIP LOCKED sweeps per table](0011-worker-loop-with-leases.md) | accepted | `python -m app.worker`; lease, call outside transactions, apply; crashed leases expire |
| 0012 | [Search: live, uncached, ranked with reasons, failures as result states](0012-search-live-ranked-status.md) | accepted | Always 200 with complete/partial/empty/failed; trip-scoped query; deterministic explained ranking; no cache |
| 0013 | [Documents: frozen snapshot, worker generation, link-once publishing, verified downloads](0013-documents-snapshot-worker-publish.md) | accepted | Snapshot at request (REPEATABLE READ, hash dedupe); insert-only status events; worker publishes via os.link under per-attempt names; downloads verify hash |
| 0014 | [Status updates: trip_events outbox, commit-ordered per trip, streamed as SSE hints](0014-trip-events-outbox-sse.md) | accepted | Event per change in the same transaction; per-trip lock taken last for commit order; polled SSE with ready/Last-Event-ID resume, revoked, bounded lifetime |
| 0015 | [Assistant: read-only MCP tools over HTTP, a manual tool loop, the model behind an interface](0015-assistant-mcp-tool-loop.md) | accepted | `mcp` + `google-genai`; 5 read-only tools at /mcp with short-lived bearer token and shared authorize(); manual step-capped loop; `fake` model by default |
| 0016 | [Frontend: thin React SPA behind a same-origin nginx proxy, types from the app's OpenAPI](0016-frontend-spa-same-origin.md) | accepted | Vite+React+TS+TanStack Query, hash router; nginx proxies /api same-origin (SSE unbuffered); server state only, refetch on events; types from app OpenAPI with snapshot test; Node local or in node:22 |
| 0017 | [Modular monolith, with the provider mock as a separate process](0017-modular-monolith-separate-provider-mock.md) | accepted | One `app/` package, module per area; api + worker from one image on one Postgres; mock is its own process and DB, reached only over HTTP via `app/providers/` |
| 0018 | [Money: Decimal, NUMERIC(12,2), two-decimal strings on the wire](0018-money-decimal-strings-rounding.md) | superseded by 0019 | Never float; contract-shaped strings at every edge, `:.2f` out; whole cents so sums are exact; only the budget percentage rounds, half-up |
| 0019 | [Money: Decimal, NUMERIC(12,2), two-decimal strings, and a storable-amount limit](0019-money-with-storable-amount-limit.md) | accepted | 0018 plus: provider amounts above 9,999,999,999.99 are refused as malformed at parse time (failed search, 503, or unknown booking), never a DB error; supersedes 0018 |
