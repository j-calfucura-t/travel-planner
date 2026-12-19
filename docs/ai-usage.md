# AI usage note

## Tools and models
- **Claude Code** (Claude Pro plan) for development. Sonnet for routine modules; Opus for design of the provider mock, bookings and concurrency.
- **Gemini (free tier)** only as the application's runtime assistant model, behind `app/assistant/llm/`.

## Development harness (committed)
| Piece | Purpose |
|---|---|
| `CLAUDE.md` | Project rules and invariants Claude must follow |
| `docs/plan.md` | Build plan and priorities |
| `.claude/settings.json` | Permission allowlist; denies edits to `openAPI.json` and reads of `.env`; post-edit ruff hook |
| `.claude/commands/new-module.md` | `/new-module` — plan → tests first → implement → verify |
| `.claude/commands/verify.md` | `/verify` — run checks, report real output, audit invariants |
| `.claude/commands/adr.md` | `/adr` — record a decision in `docs/decisions/` |
| `.claude/commands/failure-scenario.md` | `/failure-scenario` — reproducible `make demo-*` |
| `.claude/agents/contract-reviewer.md` | Subagent: mock + client vs OpenAPI contract |
| `.claude/agents/security-reviewer.md` | Subagent: authorization across REST, SSE, MCP |

How to use: open the repo in Claude Code; start each module with `/new-module <name>`; run `/verify` before committing; `/adr` for decisions. Requires Claude Code and `uv`, Docker.

## How I worked
- What I decided myself: (architecture, invariants, which edge cases to test…)
- What I delegated: (boilerplate, fixtures, test scaffolding…)

## How I verified output
- Tests written against guarantees, each observed failing before the fix.
- Contract validation of mock responses against `openAPI.json`; contract file hash test.
- Subagent reviews (contract, security) + manual diff review.
- Failure scenarios run end-to-end (`make demo-*`).

## Where the AI was wrong (caught during review)
| Date | What it produced | Why it was wrong | How it was caught | Fix / commit |
|---|---|---|---|---|
| | | | | |

## Limitations
- (what was not verified)
