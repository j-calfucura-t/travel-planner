# 0010 — One active booking attempt per item, by locking the item row

- Status: accepted
- Date: 2026-12-19

## Context
prd.md US-08: retrying a booking intent must not create duplicate bookings. The provider
deduplicates per idempotency key, but a double click or two editors would create two attempts
with two keys, which the provider would treat as two bookings. Under ADR 0009 status is not a
column, so the planned partial unique index on active attempts is not possible.

## Decision
Creating an attempt locks the itinerary item row (`SELECT … FOR UPDATE`), looks for an active
attempt for that item (requesting, pending, unknown, not_accepted, unresolved or confirmed),
and returns it with 200 instead of creating a new one. Removing an item takes the same lock and
refuses with 409 BOOKING_ACTIVE while an active attempt exists. A new attempt (new key and
reference) is allowed only after the previous one closed: failed, rejected or failed_request.

## Alternatives considered
- **Partial unique index on attempts by status**: needs a mutable status column, which ADR
  0009 rules out.
- **A mutable `active_booking` slot table with a unique item_id**: a second piece of state to
  keep consistent with the events, for what a row lock already gives.
- **Client-side double-click protection only**: does not cover two editors or two tabs.
- **Derive the key from the item id**: one key per item forever, so a legitimate second intent
  after a rejection (with new terms) would get IDEMPOTENCY_CONFLICT.

## Consequences
- Guarantees: at most one active attempt, and therefore at most one provider booking, per
  item; a booked item is never removed and a removed item never booked.
- Limitations: concurrent requests for the same item queue briefly on the lock (transaction A
  only; never during the provider call); correctness relies on every writer taking the lock,
  which the two code paths do and the tests check.
- Verified by: test_concurrent_requests_same_item_one_attempt_one_provider_booking,
  test_second_request_returns_existing_attempt, test_cannot_remove_item_with_active_booking,
  test_concurrent_remove_and_book_never_both_succeed.
