# 0002 — Fault injection plane

- Status: accepted
- Date: 2026-12-19

## Context
The guide asks for reproducible failure scenarios: partial and failed searches, rate limits, slow
providers, and lost booking responses (US-03, US-08). The application must not depend on control
endpoints, which are outside the public contract.

## Decision
`/_control` routes outside `/v1`, mounted only when `MOCK_CONTROL_ENABLED=true` and protected by
`X-Control-Token`. Faults are stored in the mock database, per supplier (`fail`, `rate_limit`, `slow`)
or per contract operationId (`unavailable`, `rate_limit`, `delay`), optionally limited by a use count.
`commit_then_reset` commits the booking, sends headers and part of the body, then drops the
connection; `commit_then_hang` commits, then delays the response past the client's timeout.

## Alternatives considered
- **Network proxy (toxiproxy-style)** — an extra service, and it cannot commit before dropping, so it
  cannot produce the "accepted but response lost" case.
- **Faults selected by request headers** — the app would have to send them, breaking independence
  from mock internals.
- **Random failure rates** — not reproducible in tests or demos.

## Consequences
- Guarantees: deterministic failure scenarios for tests and `make demo-*`; 503/429 faults fire before
  any work, so they never create a booking.
- Limitations: one fault per supplier/operation at a time; control plane must stay disabled outside
  tests and demos; application code must never call it (checked by `/verify`).
- Verified by: `tests/provider_mock/test_operation_faults.py`, `test_lost_response.py`,
  supplier-fault tests in `test_search.py`, `test_errors_and_auth.py::test_control_is_not_mounted_when_disabled`.
