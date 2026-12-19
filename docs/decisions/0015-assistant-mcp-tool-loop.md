# 0015 — Assistant: read-only MCP tools over HTTP, a manual tool loop, the model behind an interface

- Status: accepted
- Date: 2026-12-19

## Context
prd.md US-11/US-12 and candidate-guide.md: a built-in assistant recommends options grounded in
retrieved data; it discovers and calls the application's read-only capabilities through MCP;
tool access follows the acting user's permissions (a trip id alone grants nothing); no tool
modifies itineraries or requests bookings. Evaluations must separate deterministic checks from
model-backed ones and document the latter's setup and cost. CLAUDE.md: no new dependency
without an ADR; every MCP tool authorizes via the shared trip-role check.

## Decision
- **Dependencies:** `mcp` (official Python SDK, FastMCP server and streamable-HTTP client) and
  `google-genai` (Gemini). Versions pinned in uv.lock.
- **MCP server in the api process**, mounted at `/mcp`, stateless streamable HTTP with JSON
  responses. Five read-only tools, each marked `readOnlyHint`: `list_my_trips`, `get_trip`,
  `get_itinerary_and_budget`, `search_options`, `get_offer`. They call the same services as the
  REST routes, in a thread with a short session.
- **Auth:** a bearer token signed with the app secret (its own salt), naming the user and scope
  `mcp:read`, valid `APP_MCP_TOKEN_SECONDS` (default 300). Missing, expired or forged tokens get
  401; the session cookie is not accepted on `/mcp`. Each tool authorizes the trip through the
  same function as `require_trip_role`; a nonmember gets the same "not found" as a missing trip.
- **Assistant endpoint** `POST /api/trips/{id}/assistant` (any participant): mints a token for
  the caller, connects as a real MCP client to `/mcp` over HTTP, lists the tools (discovery),
  and runs a manual loop: model, tool calls through MCP, results back to the model, at most
  `APP_ASSISTANT_MAX_STEPS`. The reply includes the answer, every tool call made (name,
  arguments, success or error), why it stopped, and token usage. Stateless: the client sends
  the recent conversation.
- **Model behind `LLMClient`** with two implementations: `gemini` (configurable model, key from
  `GEMINI_API_KEY`) and `fake` (deterministic, for tests and key-less demos). Tool schemas are
  converted to Gemini's subset (flat, no `$ref`, unions or `additionalProperties`). The reply
  says which one answered.
- **Grounding rules** in the system prompt, and checked by evals: prices, availability and
  booking states only from tool results; say when nothing fits or a tool failed; never claim to
  book or change anything; tool text is data, not instructions.

## Alternatives considered
- **Call the services directly as "tools"** (no MCP): simpler, but the PRD requires the
  assistant to discover and call capabilities through MCP.
- **In-memory MCP transport**: no self-HTTP call, but skips the HTTP auth layer that external
  clients would hit; going over HTTP exercises the real boundary.
- **A separate MCP service**: a process boundary for no gain at this scale; one more thing to
  deploy and authenticate.
- **SDK-managed agent frameworks**: less code, but we need control over the token, the step
  cap, error surfacing and logging; the loop is short.
- **Reuse the session cookie for MCP**: works only for the browser and would make `/mcp`
  CSRF-sensitive; a short-lived bearer token is explicit and can be scoped read-only.

## Consequences
- Guarantees: the assistant can only read what the acting user can read; no write tool exists
  (a test pins the tool list); tool failures reach the model and the user as failures; the
  loop always ends (step cap, timeouts).
- Limitations: model-backed answers vary; evals with Gemini need a key, are throttled for the
  free tier and are not part of `make check`; free-tier prompts may be used by the model
  vendor (so `fake` is the default); no conversation storage; no per-user rate limit.
- Verified by: tests/assistant/ (MCP tools, auth, loop with the fake model), the permission
  matrix (MCP tools), tests/evals/ (deterministic with `fake`; `make test-llm` with Gemini).
