# 0001 — Provider mock design

- Status: accepted
- Date: 2026-12-19

## Context
The candidate guide requires a mock implemented from `docs/assignment/openAPI.json`, consumed over HTTP.
The contract demands that accepted bookings, client references and idempotency keys survive transport
failures and restarts, that concurrent identical requests create exactly one booking, that pending
bookings move to a terminal state, and that fixtures use a controllable clock. `getOffer` has no
travelers parameter, so an offer id must imply the party size.

## Decision
A separate FastAPI process (`provider_mock/`) with its own Postgres database, tables created with
`metadata.create_all`. Each catalog fixture becomes one offer row per party size (`{fixture}-p{n}`),
priced for the whole party. Duplicates are prevented by unique constraints on (caller, key) and
(caller, clientReference) plus retry-on-conflict, and acceptances are serialized with `FOR UPDATE` on
the offer row. Pending bookings store `resolve_at` and are resolved on read against a clock stored in
the database.

## Alternatives considered
- **In-memory store** — bookings and keys lost on restart, which the contract forbids.
- **SQLite** — weaker concurrent-write behavior; would not exercise real row locking.
- **Prism / generated stub** — cannot do idempotency, the atomic terms check or pending → terminal.
- **Background task for pending bookings** — breaks under a frozen clock and across restarts.
- **Alembic for the mock** — schema is fixture-owned and reset reloads it; migrations add cost, no guarantee.

## Consequences
- Guarantees: one booking per intent / reference / last unit, even with several processes;
  durable bookings, keys and clock; terminal outcomes never reverse; snapshots never change.
- Limitations: no schema migrations for the mock (reset recreates data); inventory is per offer
  instance; keys are never purged.
- Verified by: `tests/provider_mock/test_concurrency.py`, `test_idempotency.py`,
  `test_reference_conflict.py`, `test_persistence.py`, `test_booking_lifecycle.py`.
