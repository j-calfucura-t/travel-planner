# 0011 — One worker process; leased SKIP LOCKED sweeps per table

- Status: accepted
- Date: 2026-12-19

## Context
Reconciliation (ADR 0008) and, later, document generation need background work that survives
API restarts and runs in more than one process without doing the same job twice. CLAUDE.md:
"No new service, queue or dependency without an ADR."

## Decision
A `worker` compose service runs `python -m app.worker`: one loop that, on each pass, leases due
rows from a per-purpose work table (`UPDATE … WHERE due AND lease expired … FOR UPDATE SKIP
LOCKED RETURNING`), commits the lease, does the provider calls outside any transaction, and
applies the result in a short transaction. A lease that is never released (crash) expires and
the row is picked up again; every check is safe to repeat. SIGTERM stops the loop between items.
Documents will add their own table to the same loop.

## Alternatives considered
- **A broker and task queue (Redis + RQ/Celery)**: a new service and dependency, and the job
  state would live outside the database that holds the booking state, so the two can disagree.
- **Hold a row lock for the whole check**: keeps a transaction and connection open during
  provider calls; slow providers would pin connections.
- **Run the sweep inside the API process**: work stops when the API restarts or scales to zero,
  and several API replicas would need coordination anyway.
- **A generic jobs table**: one more abstraction; per-purpose tables keep each lifecycle
  explicit and queryable.

## Consequences
- Guarantees: concurrent workers never check the same attempt at once; a crash mid-check
  delays that attempt by at most one lease (2 × the HTTP timeout) and loses nothing.
- Limitations: polling (1 s idle) rather than push; throughput is one item at a time per
  worker; the clock for `next_check_at` is each process's own clock.
- Verified by: test_two_sweeps_process_each_attempt_once, test_stale_requesting_is_replayed,
  test_worker_loop_stops_when_asked; compose smoke test (worker exits 0 on SIGTERM).
