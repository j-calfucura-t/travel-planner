# 0009 — Append-only booking history; status is the latest event

- Status: accepted
- Date: 2026-12-19

## Context
CLAUDE.md: "Booking attempts, booking events and generated documents are append-only. Never
update an accepted offer snapshot." prd.md: interrupted operations must not erase confirmed
bookings, and historical booking information must stay meaningful when external data changes.
Reconciliation still needs mutable scheduling state (when to check next, how often checked).

## Decision
`booking_attempts` (key, reference, exact request body, confirmed terms) and `booking_events`
(every observation, including the provider's Booking JSON as received) are insert-only, and
Postgres triggers reject UPDATE and DELETE on both. An attempt's current status is its latest
event. The only mutable table is `booking_work` (next_check_at, checks, lease): one row per
attempt that still needs an automatic check, deleted when none does. Attempts keep the item's
title and have no foreign key to the item, so history survives the item's removal.

## Alternatives considered
- **A mutable `status` column on the attempt** (with triggers protecting the other columns):
  slightly simpler queries, but the row no longer records how it got there, and a bug or manual
  fix can rewrite history silently.
- **Mutable rows with an audit table written by the app**: two sources of truth that can
  disagree when one write is forgotten.
- **Event sourcing with projections**: correct, but a projection rebuild mechanism is more
  machinery than one "latest event" query needs.

## Consequences
- Guarantees: no code path, migration bug or manual SQL can rewrite or erase a booking's
  history; the accepted snapshot is exactly what the provider sent.
- Limitations: reading current status needs a "latest event per attempt" query (indexed on
  attempt_id, id); `booking_work` must be kept in step in the same transaction as each event;
  TRUNCATE (used by tests) is not blocked by row triggers.
- Verified by: test_attempts_and_events_reject_update_and_delete,
  test_confirmed_booking_keeps_accepted_snapshot_and_price,
  test_removing_item_after_failure_keeps_booking_history.
