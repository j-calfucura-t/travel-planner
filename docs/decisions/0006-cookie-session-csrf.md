# 0006 — Signed cookie session with a CSRF header

- Status: accepted
- Date: 2026-12-19

## Context
The PRD needs participants with distinct identities and roles, but not real accounts
(docs/assumptions.md, "Participants"; seeded identities ana, ben, cai, dev). The browser will use
EventSource (SSE) and plain `<a download>` links, and neither can send an Authorization header.
MCP clients are not browsers.

## Decision
"Log in as" a seeded user (only when `APP_DEV_LOGIN_ENABLED`) sets `tp_session`: an HttpOnly,
SameSite=Strict cookie containing the user id, signed and timestamped with itsdangerous (salt
`tp-session-v1`, max age 12 h, secret from `APP_SESSION_SECRET`; the app refuses to start without
it). Every non-GET/HEAD/OPTIONS request must carry `X-Requested-With: travel-planner`. MCP will use
a separate short-lived bearer token (later ADR).

## Alternatives considered
- **Bearer token in localStorage**: SSE and download links cannot send it, which forces tokens into
  URLs (logged, leaked through Referer), and any XSS can read it.
- **Server-side session table**: allows revocation, but adds a table, a lookup per request and a
  cleanup job. Identities are seeded test users, so revocation buys little here.
- **CSRF tokens (synchronizer / double submit)**: SameSite=Strict plus a custom header that forms
  cannot send gives the same protection for a same-origin SPA, with no token plumbing.
- **Hand-rolled HMAC instead of itsdangerous**: easy to get subtly wrong (comparison timing,
  expiry). itsdangerous is small, maintained and already a Starlette ecosystem staple.

## Consequences
- Guarantees: tampered and expired cookies get 401. Cross-site form posts cannot mutate anything.
  No secret lives in code.
- Limitations: no server-side revocation, so a copied cookie works until it expires (documented in
  assumptions). Adds the itsdangerous dependency; it shipped in 37102cf before this ADR, as that
  commit message says. Dev login is not real authentication and is off unless enabled.
- Verified by: `test_login_sets_httponly_samesite_cookie`, `test_tampered_cookie_rejected`,
  `test_expired_session_rejected`, `test_mutation_without_csrf_header_rejected`,
  `test_dev_login_disabled_returns_404`, `test_logout_clears_session`.
