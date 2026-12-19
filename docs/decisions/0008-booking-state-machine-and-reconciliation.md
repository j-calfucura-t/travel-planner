# 0008 — Booking state machine, outcome mapping and reconciliation

- Status: accepted
- Date: 2026-12-19

## Context
prd.md US-08: bookings must distinguish pending, confirmed, failed and locally unknown outcomes;
an unknown outcome is reconciled through the contract, and uncertainty never silently becomes
success. openAPI.json (createBooking): "A transport failure or missing response is not proof of
rejection"; 400/401/429/503 create no booking; a by-reference 404 "means no visible accepted record
exists at lookup time; an in-flight create may still complete later".

## Decision
Every provider answer becomes an observation, and a pure `next_status(current, observation)`
moves the attempt forward. The statuses are requesting, pending, confirmed, failed,
rejected_changed, rejected_unavailable, not_accepted, failed_request, unknown and unresolved.
Mapping: 201/200 to the booking's status; 409 changed/unavailable (or 404) to `rejected_*`;
429/503 to `not_accepted`; 400/401 to `failed_request`; timeouts, resets, 5xx and off-contract
bodies to `unknown`. Confirmed, failed and rejected never change again, and once an attempt is
uncertain a later 429/503/timeout keeps it uncertain.
A worker reconciles: pending polls by id; uncertain looks up by reference first (references
never expire, keys may), and on 404 replays the same key and identical body; not_accepted
replays after Retry-After. After N checks an uncertain attempt becomes `unresolved` (still
active, never failed), and "check again" asks once more.

## Alternatives considered
- **Treat timeouts as failures and let the user retry**: a retry with a new key books twice
  when the first request was in fact accepted, which is exactly the lost-response case.
- **Replay first, without looking up by reference**: works only while the key is retained
  (at least 7 days by contract), so an old unknown attempt could be booked again.
- **Retry inside the HTTP request until an answer arrives**: ties up the user's request,
  still needs a background path for crashes, and hides progress.
- **Give up after N checks as "failed"**: tells users nothing was booked when it may have
  been; the PRD forbids turning uncertainty into an outcome.

## Consequences
- Guarantees: no success before the provider says confirmed; a lost or in-flight request
  resolves to the provider's real outcome; each intent maps to one provider booking.
- Limitations: pending is polled for as long as it lasts (capped interval); an `unresolved`
  attempt keeps the item blocked until it resolves; 409 IDEMPOTENCY/REFERENCE_CONFLICT is
  treated as "adopt via lookup" and logged as a bug.
- Verified by: tests/bookings/test_transitions.py, test_lost_response_reconciles_to_confirmed,
  test_unknown_while_original_still_in_flight_replays_into_the_same_booking,
  test_stale_requesting_adopts_booking_the_provider_accepted,
  test_replay_rejected_after_lost_call_proves_nothing_was_booked,
  test_unknown_becomes_unresolved_never_failed_and_check_again_resolves_it.
