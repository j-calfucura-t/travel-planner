# 0007 — One trip authorization dependency, proven by a route matrix

- Status: accepted
- Date: 2026-12-19

## Context
CLAUDE.md: "Every trip-scoped endpoint, SSE stream and MCP tool authorizes via
`require_trip_role`. Nonmembers get 404, not 403." prd.md roles: the organizer manages the trip and
its members, editors change the itinerary, viewers read. A single forgotten check exposes a whole
trip, and code review alone does not reliably catch that.

## Decision
One function, `require_trip_role(min_role)`, resolves the caller's membership for `{trip_id}`.
Nonmembers get 404 `NOT_FOUND`, the same response as a missing trip. Members below the role get 403
`FORBIDDEN`. The dependency carries `.min_role`, so a test reads the mounted routes from the public
OpenAPI document and each router's dependencies. It fails if any `{trip_id}` route is missing from
the matrix or declares a different role, and the matrix then exercises every route for every role.
SSE, downloads and MCP tools will reuse the same check.

## Alternatives considered
- **Checks inside each service function**: easy to forget, and a test cannot see whether a route
  checks before doing work.
- **Middleware matching path patterns**: duplicates the routing table in a second place, and role
  rules drift away from the routes they protect.
- **403 for nonmembers**: confirms that a trip id exists. The 404 hides it at no cost, because
  nonmembers have no legitimate reason to know.
- **Policy library (Casbin, OSO)**: a new dependency and policy language for three roles.

## Consequences
- Guarantees: every trip route has exactly one declared role and enforces it. Outsiders cannot tell
  "not a member" from "does not exist". Refused calls change nothing. Anonymous callers get 401.
- Limitations: the matrix must be updated with each new route (intended: the test fails until it
  is). Membership is re-read on every request: one primary-key lookup.
- Verified by: `test_every_trip_route_declares_a_role`, `test_permission_matrix` (8 routes x 4
  users), `test_nonmember_and_missing_trip_are_indistinguishable`, `test_anonymous_requests_are_401`.
  Mutation check: making reorder viewer-level and adding an unguarded route both failed the suite.
