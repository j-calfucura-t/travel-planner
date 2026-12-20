# 0018 — Money: Decimal in Python, NUMERIC(12,2) in Postgres, two-decimal strings on the wire

- Status: superseded by 0019
- Date: 2026-12-20

## Context
The PRD says everything is USD with no conversion and asks that "itemized costs, totals, and budget comparisons use USD" and that "rounding rules are documented and produce reproducible results" (US-05). The contract's `Money.amount` is a string with exactly two decimals (`^(0|[1-9][0-9]*)\.[0-9]{2}$`) and `currency` is `USD`. Budget buckets (confirmed / at risk / estimate) and booked prices must add up exactly and match what the provider accepted.

## Decision
Money is `Decimal` in Python and `NUMERIC(12,2)` in Postgres, never `float`. At every edge it is a string with exactly two decimals: provider amounts are validated against the contract pattern and `currency: Literal["USD"]`, API inputs (budget, expected price) against the same shape, and output is always `f"{value:.2f}"`. `app/pricing` accepts only whole cents, so sums are exact and need no rounding; the one derived value, worst case as a percentage of budget, is rounded `ROUND_HALF_UP` to 2 decimals (none for a zero budget). The frontend formats the server's strings and never does arithmetic on them.

## Alternatives considered
- **Integer cents** — also exact, but every edge would convert to and from the contract's decimal strings, and amounts in logs, the database and the API would no longer read like the contract.
- **float / JSON numbers** — binary rounding (0.1 + 0.2) breaks exact totals and the "same price as accepted" comparison; JSON numbers lose the two-decimal form the contract requires.
- **Banker's rounding (ROUND_HALF_EVEN, Python's default)** — correct but surprises readers of a budget percentage; half-up is what people expect and is documented.

## Consequences
- Guarantees: totals and budget comparisons are exact and reproducible; a booking sends the expected price in the contract's exact form and replays the identical body; booked prices are kept as accepted.
- Limitations: USD only; per-person splits are not offered; the contract allows unbounded amounts but storage stops at 9,999,999,999.99: a larger provider amount would fail to store rather than be clamped (API inputs are capped at 10 integer digits).
- Verified by: `test_estimates_sum_exactly_in_decimal`, `test_rejects_amounts_that_are_not_whole_cents`, `test_utilization_rounds_half_up`, `test_zero_budget_has_no_percentage`, `test_encode_booking_request_is_the_contract_body`, `test_replay_sends_the_identical_body_and_key`, `test_budget_keeps_booked_price_after_provider_price_change`; frontend `format.test.ts` ("formats the server's decimal strings as USD without converting to a float").
