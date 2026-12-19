# Architecture decision records

One file per decision, numbered, never rewritten once accepted (supersede instead). Create with `/adr <title>`.

| # | Title | Status | Summary |
|---|---|---|---|
| 0000 | [Template](0000-template.md) | — | Copy for new ADRs |

## Expected ADRs (from docs/plan.md — create as each is implemented)
- Modular monolith + separate provider mock process
- Postgres job queue with SKIP LOCKED instead of a broker
- Optimistic concurrency on trip/itinerary version
- Booking state machine, unknown outcome and reconciliation
- Document snapshot and atomic "ready"
- SSE as hints + refetch on reconnect
- Single authorization dependency for REST, SSE and MCP (nonmembers get 404)
- Assistant: manual MCP tool loop, Gemini behind an LLM interface
- Money: Decimal, NUMERIC(12,2), rounding rule
