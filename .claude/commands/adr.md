---
description: Record an architecture decision in docs/decisions/
argument-hint: <decision title>
---

Record an ADR titled: $ARGUMENTS

1. List `docs/decisions/` and take the next number (4 digits, zero-padded).
2. Create `docs/decisions/NNNN-<kebab-title>.md` from `0000-template.md`. Fill it from the current conversation and code:
   - Context: link the PRD story / OpenAPI section that forces the decision.
   - Decision: 2–4 sentences.
   - Alternatives: at least two, each with the concrete reason it was rejected.
   - Consequences: guarantees, accepted limitations, and the test names or `make demo-*` that verify it.
3. Keep it to one screen. It will become one presentation slide.
4. Show me the draft and ask me to confirm the alternatives and trade-offs before saving.
5. Add a row to `docs/decisions/README.md`. If this supersedes an ADR, mark the old one `superseded by NNNN` and change nothing else in it.
