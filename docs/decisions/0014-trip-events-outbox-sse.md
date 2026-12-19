# 0014 — Status updates: trip_events outbox, commit-ordered per trip, streamed as SSE hints

- Status: accepted
- Date: 2026-12-19

## Context
prd.md: participants see booking and document status change; permissions apply to "status
subscriptions"; "the application can recover its view of state after disconnections without
depending on every notification arriving". State changes happen in the api and in the worker
(ADR 0011), in separate processes. Sync SQLAlchemy everywhere; only stream generators are async
(ADR 0004). No new service, queue or dependency without an ADR.

## Decision
- **Outbox.** Every committed change to a trip's shared state (trip, itinerary, members,
  booking, document) appends a `trip_events` row (kind, ref id) in the same transaction.
  Refused writes append nothing. The table is insert-only (trigger).
- **Commit order per trip.** `events.record` takes a per-trip advisory lock, held until commit,
  and is always the last statement of its transaction. A trip's events therefore become visible
  in id order, so "events after id N" never skips one. Taking the lock last keeps it out of any
  lock cycle.
- **SSE, polled.** `GET /api/trips/{id}/events` (require_trip_role viewer) polls the table every
  `APP_EVENTS_POLL_SECONDS` with a short session per poll, in a thread. A fresh connection gets
  `ready` with the trip's position (the client opens the stream, then fetches state).
  `Last-Event-ID` resumes; an impossible position gets `ready` again. Events carry kind and ref
  id only: hints, never state.
- **Authorization while open.** Membership is re-checked in every poll; a removed member gets
  `revoked`, no further events, and the stream ends.
- **Bounded streams.** Heartbeat comments when idle; each stream ends after
  `APP_EVENTS_MAX_STREAM_SECONDS` and the browser resumes; uvicorn cuts open streams 5 s into a
  shutdown.

## Alternatives considered
- **Postgres LISTEN/NOTIFY**: lower latency, but notifications are lost while nobody listens and
  need a dedicated connection per api process; the table is still needed to resume. Polling an
  indexed table every second is simpler and the latency is acceptable.
- **WebSockets**: bidirectional, but updates flow one way; EventSource gives reconnection and
  Last-Event-ID for free and works with the cookie session (ADR 0006).
- **Client polling of every resource**: no stream at all, but many requests per open page and
  still a second or more of delay; SSE keeps one connection and tells the client what to refetch.
- **No ordering lock, re-read a window of recent ids**: avoids the lock, but needs a window size
  guess and de-duplication on the client; the per-trip lock is a few lines and makes the
  guarantee exact.
- **Push full state in events**: saves a fetch, but duplicates every view's authorization and
  shape; a hint plus the normal authorized GET keeps one source of truth.

## Consequences
- Guarantees: a subscriber who keeps its last id never misses a trip event; a fresh subscriber
  never misses an event between connecting and fetching; a removed member stops receiving events
  at the next poll; refused callers get 404 or 401 like any trip route.
- Limitations: up to one poll interval of delay; one database query per open stream per poll
  (fine for this scale); `trip_events` is never pruned; ordering is per trip only; all
  event-writing transactions of a trip are serialized at commit.
- Verified by: tests/events/test_trip_events.py, tests/events/test_stream.py,
  tests/security/test_permission_matrix.py.
