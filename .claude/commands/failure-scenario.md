---
description: Create a reproducible failure/concurrency demo scenario
argument-hint: <scenario-name> <what should go wrong>
---

Create a reproducible demo scenario: $ARGUMENTS

1. Implement `scripts/demo/<scenario-name>.py` (and a `make demo-<scenario-name>` target) that:
   - resets fixtures and sets the provider clock via the mock's `/_control` endpoints (allowed here: this is a demo script, not app code)
   - injects the failure (supplier down/slow/rate-limited, price change, unavailable offer, commit-then-drop-response, worker kill, concurrent edit…)
   - drives the application ONLY through its public API as a test identity
   - prints each step: action, expected state, observed state
   - exits non-zero if observed behavior differs from expected
2. Add a matching automated test under `tests/scenarios/` if one does not exist.
3. Run it and paste the real output.
4. Add the scenario to the "Failure scenarios" table in README.md (name, what it shows, command, PRD story).
