# 0019 — Money: Decimal, NUMERIC(12,2), two-decimal strings, and a storable-amount limit

- Status: accepted
- Date: 2026-12-20
- Supersedes: [0018](0018-money-decimal-strings-rounding.md)

## Context
ADR 0018 chose Decimal / NUMERIC(12,2) / two-decimal strings and accepted one gap: the contract's `Money.amount` has no upper bound (`^(0|[1-9][0-9]*)\.[0-9]{2}$`), but the money columns stop at 9,999,999,999.99, so a larger provider amount would fail at insert as a 500. The PRD still requires USD only and documented, reproducible rounding (US-05).

## Decision
Everything in 0018 stands: `Decimal` in Python, `NUMERIC(12,2)` in Postgres, never `float`; contract-shaped two-decimal strings at every edge, `f"{value:.2f}"` out; `app/pricing` accepts only whole cents so sums are exact; the only derived value (worst case as a percentage of budget) rounds `ROUND_HALF_UP` to 2 decimals. In addition, the provider client refuses any amount above `MAX_AMOUNT` = 9,999,999,999.99 as a malformed response, at parse time, before it can reach the database.

## Alternatives considered
- **Keep the gap (0018 as is)** — unreachable with the mock, but a real provider bug would surface as a 500 with no explanation, against "no status claims success" and the failure-reporting rules.
- **Wider columns (e.g. NUMERIC(18,2))** — moves the limit without removing it, needs a migration, and API inputs would still stop at 10 integer digits.
- **Skip only the oversized offer in a search** — friendlier, but every other off-contract value fails the whole response; one rule for all contract violations is easier to reason about.

## Consequences
- Guarantees: as in 0018, plus an oversized amount surfaces as a failed search, a 503 "nothing was saved" when adding or reviewing the offer, or an `unknown` booking that reconciles; never a database error.
- Limitations: USD only; no per-person split; one oversized offer fails its whole search.
- Verified by: the 0018 tests (`test_estimates_sum_exactly_in_decimal`, `test_rejects_amounts_that_are_not_whole_cents`, `test_utilization_rounds_half_up`, `test_zero_budget_has_no_percentage`, `test_encode_booking_request_is_the_contract_body`, `test_replay_sends_the_identical_body_and_key`, `test_budget_keeps_booked_price_after_provider_price_change`, frontend `format.test.ts`), plus `test_amount_too_large_to_store_is_malformed`, `test_largest_storable_amount_is_accepted`, `test_max_amount_matches_the_money_columns`.
