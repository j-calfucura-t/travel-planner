# 0003 — Serialize booking requests per key and reference

- Status: accepted
- Date: 2026-12-19
- Refines: 0001 (adds a locking step; 0001's other decisions stand)

## Context
openAPI.json (createBooking): "Concurrent identical requests create exactly one booking; the
others return that same record." ADR 0001 relied on unique constraints plus a `FOR UPDATE` lock
on the offer row. When the winner sold out the offer, an identical request that had already passed
the key check waited on that row lock, then re-checked terms the winner had just changed and
answered 409 OFFER_UNAVAILABLE for an accepted booking. The contract-reviewer found this, and it
reproduced in 5/5 runs, with up to 14 of 20 retries rejected.

## Decision
Each createBooking transaction first takes `pg_advisory_xact_lock` on (caller, Idempotency-Key),
then on (caller, clientReference), always in that order, and reads the mock clock only after
acquiring them. Requests for the same intent or reference run one at a time, so a later one sees
the earlier commit and replays it (200) or gets REFERENCE_CONFLICT. Unique constraints and the
offer row lock stay as the last line of defense.

## Alternatives considered
- **Retry after a 409 from the terms check**: hides genuine rejections behind a retry loop and
  evaluates every real OFFER_CHANGED twice; the behavior is harder to explain.
- **Lock the offer row before resolving the key**: serializes all bookings of an offer, not just
  identical intents. It does not cover one key reused across different offers, and an unknown
  offer would answer 404 before the key is resolved.
- **SERIALIZABLE isolation**: conflicts surface as serialization failures that need a retry loop
  anyway, with more aborted work under contention.
- **Unique constraints alone (status quo)**: this is the design that failed.

## Consequences
- Guarantees: an identical request that loses the race gets the winner's booking, never a
  rejection caused by the winner's own acceptance. A new key with a taken reference gets
  REFERENCE_CONFLICT even when the offer sold out. No lock cycles, because key locks are taken
  before reference locks.
- Limitations: Postgres-specific. Lock ids are 64-bit hashes, so a collision only serializes two
  unrelated requests (slower, never wrong). A slow request delays its own retries for the length
  of its short transaction.
- Verified by: `test_concurrency.py::test_concurrent_identical_requests_on_last_unit_all_get_the_same_booking`,
  `::test_concurrent_same_reference_on_last_unit_get_reference_conflict` (both failed before
  the fix), plus the existing concurrency and lost-response tests (5/5 runs).
