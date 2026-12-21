# AI usage note

## Tools and models

- **Claude Code** (Claude Pro plan) for all development, using Claude Opus 5.5. Every commit
  carries a `Co-Authored-By` line naming it.
- **Gemini** (free tier, `gemini-3.5-flash-lite`) is used only as the application's runtime
  assistant model, behind `app/assistant/llm/`. The default is a deterministic stand-in model,
  so nothing needs a key except `make test-llm`.

## Development harness (committed)

| Piece | What it does |
|---|---|
| [CLAUDE.md](../CLAUDE.md) | Project rules: stack, commands, the invariants that must never be broken, code layout, workflow (plan first, tests first, one guarantee per commit, real command output) |
| [docs/plan.md](plan.md) | Build plan, priorities, cut order and the accepted limitations |
| `.claude/settings.json` | Allows routine commands (`make`, `uv run`, `docker compose`, read-only git). Denies edits to `openAPI.json` and reads of `.env`. After every edit, a hook runs `ruff format` and `ruff check --fix` |
| `.claude/commands/new-module.md` | `/new-module <name>`: read the rules and the PRD stories, then plan and **stop for approval**; then write tests, show them failing, implement, run `make check` and summarize what is and isn't covered |
| `.claude/commands/verify.md` | `/verify [focus]`: run `make check`, check the diff against the invariants, run the focus demo, and report pass/fail with evidence. It fixes nothing |
| `.claude/commands/adr.md` | `/adr <title>`: draft the next numbered ADR from the template, show it for confirmation, then save it and add it to the index |
| `.claude/commands/failure-scenario.md` | `/failure-scenario <name>`: a `scripts/demo/` script plus a test in `tests/scenarios/` and a README row |
| `.claude/agents/contract-reviewer.md` | Subagent: reviews `provider_mock/` and `app/providers/` against `openAPI.json` |
| `.claude/agents/security-reviewer.md` | Subagent: reviews authorization across REST, SSE, downloads and MCP tools |

**How to use it.**
1. Open the repository in Claude Code. It reads `CLAUDE.md` automatically.
2. Start each module with `/new-module <name>` and review the plan before saying yes.
3. Run `/verify` before each commit (not needed for docs-only changes).
4. Record decisions with `/adr`.
5. Run the review subagents after changing the provider client or the mock (`contract-reviewer`), and after changing trip routes, streams or tools (`security-reviewer`).

**Requirements.**
- Claude Code with any Claude plan.
- uv, Docker with Compose v2, and make.
- Node is optional, since `make` falls back to a container.
- A Gemini API key, only for `make test-llm`.

`.env` and `.claude/settings.local.json` are git-ignored.

## How I worked

- **Plan first, then approve.**
  - Every module started as a written plan: responsibilities, invariants and how each is enforced, failure modes, and the named tests that prove each guarantee.
  - Code was written only after I approved the plan.
  - Before any code, I had the AI challenge the overall build plan against the PRD and the contract.
- **Decisions stayed with me.** The AI drafted 19 ADRs, each with alternatives. I confirmed each
  one before it was saved. Choices between options (for example Node in Docker and locally,
  which screen to finish first, and which ADRs to skip) were mine.
- **Delegated:** implementation within an approved plan, test code, fixtures, the provider mock,
  the frontend screens, the demo scripts and first drafts of the documentation.
- **Small steps:** one guarantee per commit (over 50 commits). Each commit message names the
  guarantee and the test that proves it.

## How I verified output

- **Tests first, seen failing.** Each guarantee's test was run before the fix and failed for the
  right reason (output shown in the session), then passed. Failure demos got an extra "teeth"
  check: remove the injected fault and confirm the scenario reports FAIL.
- **Real infrastructure.** Integration tests use real Postgres, a real mock process and a real
  app server. Concurrency tests use real threads (for example 20 simultaneous identical
  bookings).
- **The contract is checked mechanically.** Mock responses are validated against
  `openAPI.json`, and a test pins the contract's sha256.
- **The contract-reviewer subagent** reviewed the mock and the provider client five times. Its
  findings became failing tests, then fixes (see below).
- **The security-reviewer subagent** audited every trip route, stream, download and MCP tool
  once, at the end (2026-12-20). It found no access for nonmembers or viewers and no cross-trip
  id access, and reported four issues; each became a failing test, then a fix (see below).
- **Real model runs.** `make test-llm` runs seven grounded eval cases on Gemini (7/7 on
  2026-12-19). The stand-in model hid a protocol bug that only a real run exposed.
- **End to end.** All seven `make demo-*` scenarios ran against the compose stack through
  nginx with the real worker, and so did `make smoke-frontend`.
- **Claims in the docs checked against code.** Every test name, link and behaviour cited in the
  README and architecture.md was checked against the repository before committing.

## Where the AI was wrong (caught during review)

| Date | What it produced | Why it was wrong | How it was caught | Fix / commit |
|---|---|---|---|---|
| 2026-12-19 | Provider mock booking: duplicates prevented by unique constraints and an offer row lock | An identical retry racing the winner on the last unit got 409 `OFFER_UNAVAILABLE` for a booking that *was* accepted. The contract says it must get the same booking | contract-reviewer; reproduced 5/5 runs (up to 14 of 20 retries rejected) | Advisory locks per key and reference, [ADR 0003](decisions/0003-serialize-booking-requests.md); `2a5b2aa` |
| 2026-12-19 | Mock error handling | Unexpected errors were not contract-shaped; `/v1/bookings/` redirected with 307, which a client re-POSTs; 405 lost its `Allow` header | contract-reviewer | `d2bb7a6` |
| 2026-12-19 | App provider client `getOffer` | `.`/`..` ids could reach another URL; any 404 was treated as "offer missing" (a misconfigured URL would look like no offers); loose date parsing; uncapped Retry-After | contract-reviewer | `44d133f` |
| 2026-12-19 | Gemini adapter | It dropped Gemini 3's `thought_signature`, so every conversation that used a tool failed with HTTP 400. The fake model could not show this | Running `make test-llm` on the real model | `3e592fa` |
| 2026-12-19 | Default model `gemini-2.5-flash` | Out-of-date knowledge: Google answers 404 to new keys for that model | Real run | `dda8a96` |
| 2026-12-19 | Booking status label | The UI text for `unresolved` contained "booked", which suggests an outcome the system hasn't seen | Frontend test: `unknown and unresolved say the outcome is unknown, never booked or failed` | `287cdcb` |
| 2026-12-19 | Belief that nginx `proxy_buffering on` delays SSE | The test still passed with buffering on. The real risk is buffering plus gzip with `X-Accel-Buffering` ignored | Requiring the smoke test to fail first | `gzip off` on the events route; `653d345` |
| 2026-12-20 | Permissions demo: the outsider's event-stream check read the response body | If access were wrongly granted, the demo would hang on an endless stream instead of failing | Teeth check (outsider made a member) | Fixed before `ce4bfac` |
| 2026-12-20 | Supplier-down plan: "all suppliers rate-limited gives 429" | The mock answers 503 when several suppliers fail; 429 only when one supplier was queried | Reading the mock while writing the scenario | Demo uses the operation-level 429; `31b9f31` |
| 2026-12-20 | README draft | Invented assistant eval case names; said any 5xx means `unknown` (429/503 mean `not_accepted`); misdescribed the smoke tests | Checking each claim against code before committing | Corrected in `ac35ed9` |
| 2026-12-20 | architecture.md booking state diagram | Wrong transitions (5xx → unknown; conflict moving `unresolved` back to `unknown`) | Comparing it with `app/bookings/transitions.py` | Corrected in `8a73325` |
| 2026-12-20 | Assistant endpoint | Without `APP_MCP_URL`, the MCP address (and the bearer token sent there) came from the request's Host header: a forged Host made the server connect where the caller chose | security-reviewer | `5218a5a` |
| 2026-12-20 | Auth routes | The user list was served to anonymous callers even with "log in as" turned off | security-reviewer | `a8e2a65` |
| 2026-12-20 | Settings validation | The app accepted the published demo session secret outside a demo; and a refused startup echoed every setting's value (the tail of a real key showed up while testing the fix) | security-reviewer; then running the fix against the compose image | `d62895c` |
| 2026-12-20 | Test fixture for `/_control` | Reset the mock only on setup, so an injected fault leaked into later tests (25 errors when two folders ran together; `make check` hid it) | Running affected folders on their own while fixing the above | `de86635` |
| 2026-12-21 | Demo harness disk-fault helper | It damaged "the first file whose sha256 matches". Rendering is deterministic, so an older document with the same bytes (same trip name and version) was damaged instead of the demo's own, and `demo-document-recovery` failed on a second run against the same stack | Re-running the demos to record them with asciinema | Target `<document_id>.*` and check the hash; `test_damage_file_targets_the_named_document_even_when_another_has_the_same_bytes` |

## Limitations

- **The security review was a single read-only pass** (code tracing plus `tests/security`). It
  did not cover dependency vulnerabilities, container hardening or prompt injection beyond the
  tools being read-only.
- **No real-browser walkthrough yet.** The frontend is covered by component tests (vitest) and
  smoke tests through nginx only.
- **The Mermaid diagrams in architecture.md have not been rendered;** their syntax was checked by
  eye.
- **Gemini evals vary between runs.** One case needed a rerun after a transient 503 from Google.
  Free-tier prompts may be used by Google.
- **Not verified by any test:** the proposed deployment (it isn't provisioned), and behaviour under
  load beyond the concurrency tests.
