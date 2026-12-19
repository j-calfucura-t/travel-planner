# 0004 — Synchronous SQLAlchemy; async only at the edges

- Status: accepted
- Date: 2026-12-19

## Context
Every guarantee in this app is a database guarantee: version checks (prd.md US-06 concurrent
edits), commit-before-call booking attempts, append-only history. They must be easy to read,
and provable with real concurrent requests in tests. The plan (docs/plan.md, "Sync vs async")
flagged mixing sync and async styles as the bigger risk on a 2-day timeline.

## Decision
SQLAlchemy 2 in synchronous mode with psycopg 3. Endpoints are plain `def` and run in FastAPI's
threadpool; each use case owns one short, explicit transaction. Only the SSE generator and the
MCP tools will be `async`, and they call the same services through `anyio.to_thread.run_sync`.
Engine pool: 10 connections, 20 overflow, pre-ping.

## Alternatives considered
- **AsyncSession everywhere**: lazy loading raises outside awaited contexts, so every relationship
  needs eager loading planned up front. Alembic and the test fixtures need async variants, and a
  forgotten `await` fails silently. That is a lot of new failure modes for no measured need.
- **Mixed, choosing per module**: two sets of session helpers and transaction rules, and the same
  service could not be called from both styles.

## Consequences
- Guarantees: transactions are visible in the code (`session.commit()` / `rollback()` at use-case
  boundaries). Concurrency tests use real threads against live servers and real Postgres.
- Limitations: throughput is bounded by the threadpool (40 by default) and the pool (30
  connections). A slow provider call holds a worker thread, though not a DB connection: provider
  calls happen outside transactions. That is fine for a demo-scale app; revisit if SSE fan-out grows.
- Verified by: `test_concurrent_trip_updates_one_wins`, `test_concurrent_adds_same_version_one_wins`
  (6 concurrent requests, 5/5 runs), `test_provider_timeout_returns_503_quickly`.
