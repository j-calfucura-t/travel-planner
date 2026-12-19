# 0016 — Frontend: thin React SPA behind a same-origin nginx proxy, types from the app's OpenAPI

- Status: accepted
- Date: 2026-12-19

## Context
The candidate guide asks for a frontend that lets users "complete the required workflows and understand their outcomes"; polish is not graded. Several PRD criteria are about what the user sees: estimate vs confirmed (US-03, US-05), pending/confirmed/failed/unknown (US-08), whether a change was saved (US-06), document progress after reload (US-09), and recovering the view after a disconnect (cross-cutting). The API already authenticates with an HttpOnly SameSite=Strict cookie plus a CSRF header (ADR 0006) and streams status hints over SSE (ADR 0014). `EventSource` and `<a download>` cannot send headers, so the browser must reach the API on the same origin.

## Decision
A Vite + React + TypeScript SPA with TanStack Query and a small hash router, served by nginx. nginx proxies `/api` to the API on the same origin, with buffering off for the event stream (not `/mcp`). The UI shows server state only: no optimistic updates, no money arithmetic (decimal strings are formatted, never parsed to float), and every event or reconnect triggers a refetch. TS types come from the **app's** OpenAPI via `openapi-typescript`; a committed snapshot is compared with `app.openapi()` in `make check`. `make` runs Node locally when `npm` is on PATH, otherwise in a `node:22` container.

## Alternatives considered
- **Server-rendered pages (Jinja/HTMX) in the API** — no Node at all, but the status-heavy screens (booking review, live document progress, chat) need client state and SSE handling anyway, and it couples UI to the API process.
- **Vite dev server or CORS to a separate origin** — cross-origin cookies would need SameSite=None and CORS credentials, weakening ADR 0006; nginx same-origin keeps Strict cookies and needs no CORS.
- **react-router / a component library / ESLint** — more dependencies for ~8 screens; a hash router is 30 lines and `tsc --strict` catches what matters here.
- **Hand-written API types** — drift silently when the backend changes; the snapshot test fails instead.

## Consequences
- Guarantees: the UI never shows a success the server did not report; itinerary writes send the version shown and surface 409 with current state; the view recovers after disconnects (refetch on `ready`, focus, and 5 s polling while anything is pending/unknown); backend schema changes break the frontend build visibly.
- Dependencies: react, react-dom, @tanstack/react-query, vite, @vitejs/plugin-react, typescript, openapi-typescript, vitest, @testing-library/react, @testing-library/user-event, jsdom.
- Limitations: functional UI only; no drag-and-drop (up/down reorder); no merge on conflict (reload and redo); assistant chat not persisted; Node in Docker makes frontend tests slower (~30 s).
- Verified by: `test_frontend_types_match_the_app_api`; vitest suites (client, money, status, PlanTab, BookingFlow, SearchTab, DocumentsTab, useTripEvents); `make smoke-frontend` (`sse_through_nginx_arrives_unbuffered`).
