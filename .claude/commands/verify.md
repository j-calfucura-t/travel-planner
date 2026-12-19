---
description: Run all checks and report real results
argument-hint: [optional focus area]
---

Verify the current state of the repo. Focus (optional): $ARGUMENTS

1. Run `make check`. Report the actual counts of passed / failed / skipped and paste every failure verbatim.
2. Run `git diff --stat` and check the diff against the invariants in `CLAUDE.md` (money types, authorization on every trip-scoped endpoint / SSE / MCP tool, booking attempt committed before provider call, append-only history, document ready only after atomic write, no app code touching provider_mock or /_control, openAPI.json untouched).
3. If a focus area is given, also run its `make demo-*` scenario if one exists.
4. Report:
   - pass/fail per check with evidence
   - invariant violations found (file:line)
   - what was not verified and why
Do not fix anything in this command. Do not summarize failures as passes.
