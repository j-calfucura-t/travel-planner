# 0012 — Search: live, uncached, ranked with reasons, failures as result states

- Status: accepted
- Date: 2026-12-19

## Context
prd.md US-03: users must tell a complete search, partial results, an empty result and a failed
search apart; successful results stay useful when another supplier fails; offers are never
presented as bookings or guaranteed prices; freshness is clear. openAPI.json (searchOffers):
partial results are 200 with `partial=true` and one warning per failed supplier; no successful
supplier is 503 (429 for a rate-limited single-supplier query); search holds no inventory.

## Decision
`GET /api/trips/{id}/search?category&destination` asks the provider live every time, with the
trip's dates, party size and origin. It always answers 200 with `status` complete, partial,
empty or failed, plus warnings, failure code and `retry_after`, the provider's `searchedAt`, the
earliest quote expiry and a "quotes, not bookings" notice. Results are ordered by a pure,
deterministic function (available, fits the dates, within the remaining worst-case budget, no
conflict with the plan by the itinerary's OVERLAP rule, price, offer id), and each result
carries its reasons. Nothing is saved; selecting a result re-fetches the offer when adding it.

## Alternatives considered
- **Cache search results**: faster repeat searches, but cached prices and availability go stale
  silently, which US-03's freshness rule forbids, and the grading values correctness over speed.
- **503 for a failed search** (as when adding an item): clients would handle failed searches on
  an error path, apart from the other three states the PRD asks them to compare.
- **Provider order or score-based ranking**: provider order is arbitrary; a weighted score is
  hard to explain. Lexicographic keys give an order a user (and the assistant) can explain in
  one sentence per result.
- **Client-chosen dates and party size**: results could then fit a different trip than the one
  being planned, and adding them would be flagged straight away.

## Consequences
- Guarantees: the four states are unambiguous in one shape; a partial result keeps the working
  suppliers' offers; the same inputs always give the same order; no stale data is shown.
- Limitations: every search costs a provider call (rate limits apply, shown as `failed` with
  `retry_after`); searching other dates or party sizes means changing the trip; no supplier
  filter.
- Verified by: tests/search/test_ranking.py, tests/search/test_search_api.py,
  tests/providers/test_client_search.py.
