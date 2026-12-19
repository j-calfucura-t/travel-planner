---
description: Plan, test-first implement, and verify one module
argument-hint: <module-name> [scope notes]
---

We are starting module: $ARGUMENTS

1. Read `CLAUDE.md`, the relevant section of `docs/plan.md`, and the PRD stories / OpenAPI operations this module covers. Read only the existing code this module touches.
2. Produce a plan and STOP for my approval:
   - responsibilities and public interface (routes, functions, tables)
   - invariants from CLAUDE.md that apply and how they are enforced
   - data model / migration changes
   - failure modes (provider slow/failing, concurrent requests, crash mid-operation) and the intended behavior
   - the tests that prove each guarantee, named
   - anything ambiguous (propose an entry for `docs/assumptions.md`)
   - decisions worth an ADR
3. After approval: write the tests first and run them to show they fail for the right reason.
4. Implement the smallest code that makes them pass. No speculative abstractions.
5. Run `make check` and paste the real summary output.
6. Summarize: what was built, which tests prove which guarantee, what is NOT covered, ADRs/assumptions to record. Suggest a commit message (one guarantee per commit).
