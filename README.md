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
| No duplicates | Five simultaneous "Book" requests for one option create one attempt (one 201, the others get the same attempt back) and one provider booking. With the provider busy (429) the attempt is `not_accepted`, nothing booked; the worker retries the identical request with the same Idempotency-Key until it is `confirmed`, still one booking. | `make demo-no-duplicates` | US-08 |
| Price change | The price rises after the option was added: review flags it and asks for confirmation; booking at the old terms is `rejected_changed` with nothing booked; booking the confirmed new terms gives `confirmed` at the new price with the accepted offer stored; a later provider price change leaves the booked price and the budget's confirmed total unchanged. An option that became unavailable is not bookable, and forcing it gives `rejected_unavailable`. | `make demo-price-change` | US-07, US-05 |
| Edit conflict | Two editors open the same plan version; the second save is refused with 409 `VERSION_CONFLICT` and the current plan (the first editor's change in it), changing nothing; reapplying on the current version succeeds, both changes are kept and the version moved once per saved change. A stale trip edit is refused the same way. | `make demo-edit-conflict` | US-06 |
| Permissions | A viewer reads the trip, plan, bookings and documents, downloads a document and asks the assistant, but adding an item, booking, generating a document and renaming the trip are 403, and nothing changes. A nonmember gets 404 on the trip, plan, event stream, document download, assistant and writes, the same answer as a trip id that does not exist, and the trip is not in their list. Not logged in: 401; `/mcp` without a token: 401 (reached on the API at :8000, since nginx does not expose `/mcp`; set `DEMO_MCP_URL` to change it). | `make demo-permissions` | US-02, US-12 |
| Supplier down | One supplier fails: the search is `partial`, a warning names that supplier and the other suppliers' results are still shown; a supplier past the provider's time budget is reported the same way (`PROVIDER_TIMEOUT`). When the whole provider is rate-limited or down, the search is `failed` with the reason (and `retry_after` for 429), never an empty "no options" list. Once the faults clear, the search is complete again. | `make demo-supplier-down` | US-03 |

Each run creates a new trip; `make reset` empties the compose databases.
