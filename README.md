# Travel Planner

> Work in progress: the full README (setup, architecture, guarantees, limits) is written at the
> end of the build. This file currently documents the failure demos.

## Failure scenarios

Each demo injects a failure through the provider mock's `/_control` plane, drives the app only
through its public API (through nginx, as the seeded test identities), prints every step as
*action / expected / observed*, and exits non-zero if anything differs. `make demo-<name>`
starts the compose stack if needed (copy `.env.example` to `.env` first) and leaves it
running; `make demo-all` runs them all. The same scenario code runs as an automated test in
`tests/scenarios/` (part of `make check`), where one worker pass stands in for the worker.

| Demo | What it shows | Command | PRD |
|---|---|---|---|
| Lost response | The provider commits a booking and the connection drops before the answer. The attempt is `unknown` (not failed, not booked) and counted at risk in the budget; the worker reconciles it by client reference to `confirmed`; the provider holds exactly one booking. | `make demo-lost-response` | US-08 |

Each run creates a new trip; `make reset` empties the compose databases.
