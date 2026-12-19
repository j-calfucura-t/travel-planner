# Architecture decision records

One file per decision, numbered, never rewritten once accepted (supersede instead). Create with `/adr <title>`.

| # | Title | Status | Summary |
|---|---|---|---|
| 0000 | [Template](0000-template.md) | — | Copy for new ADRs |
| 0001 | [Provider mock design](0001-provider-mock-design.md) | accepted | Own Postgres, offers per party size, DB constraints + row lock, pending resolved on read |
| 0002 | [Fault injection plane](0002-fault-injection-plane.md) | accepted | Token-guarded /_control, stored counted faults, commit-then-drop lost responses |
| 0003 | [Serialize booking requests per key and reference](0003-serialize-booking-requests.md) | accepted | Advisory locks on (caller, key) then (caller, reference): race losers replay; refines 0001 |

## Expected ADRs (from docs/plan.md — create as each is implemented)
- Modular monolith + separate provider mock process
- Sync SQLAlchemy (psycopg 3); async only in SSE and MCP tools
- Worker loops with SKIP LOCKED per table instead of a broker or generic job queue
- Optimistic concurrency on a single trip version (trip fields + itinerary)
- Booking state machine, provider outcome mapping, unknown outcome and sweep reconciliation
- One active booking attempt per itinerary item (app-level duplicate prevention)
- Document snapshot, dedupe by snapshot hash, atomic "ready"
- trip_events outbox + SSE as hints, refetch on reconnect
- Cookie session for the browser, bearer token for MCP
- Single authorization dependency for REST, SSE, downloads and MCP (nonmembers get 404)
- Assistant: manual MCP tool loop, Gemini behind an LLM interface
- Money: Decimal, NUMERIC(12,2), rounding rule
