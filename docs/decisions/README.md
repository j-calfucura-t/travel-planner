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

## Expected ADRs (from docs/plan.md — create as each is implemented)
- Modular monolith + separate provider mock process
- Worker loops with SKIP LOCKED per table instead of a broker or generic job queue
- Booking state machine, provider outcome mapping, unknown outcome and sweep reconciliation
- One active booking attempt per itinerary item (app-level duplicate prevention)
- Document snapshot, dedupe by snapshot hash, atomic "ready"
- trip_events outbox + SSE as hints, refetch on reconnect
- Bearer token for MCP (browser cookie session: 0006)
- Authorization for SSE, downloads and MCP reuses 0007's dependency (extend or supersede when built)
- Assistant: manual MCP tool loop, Gemini behind an LLM interface
- Money: Decimal, NUMERIC(12,2), rounding rule
