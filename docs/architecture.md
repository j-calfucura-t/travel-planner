# Architecture

This is a short explanation of how the travel planner is built and why. It covers the main
decisions and the alternatives turned down, what the system guarantees when things fail, and
its known limits. Each decision has a full record in [decisions/](decisions/README.md). The
tests that prove each guarantee are listed in the
[README](../README.md#guarantees-and-where-they-are-proven).

## The one rule

Travel data changes, providers fail, and several people edit at once. The PRD asks the product
to tell **estimates, confirmed outcomes and uncertainty** apart. So the system never shows an
outcome it has not observed:

- A booking whose answer was lost is `unknown` until the provider says otherwise.
- A search where one supplier failed is `partial`.
- A document is `ready` only once its file is on disk and hashed.
- An edit based on an old version is refused, not merged.

Almost every decision below follows from this rule.

## System shape

```mermaid
flowchart LR
  browser[Browser<br/>React SPA]
  subgraph stack[docker compose]
    nginx[frontend<br/>nginx :8080]
    api[api<br/>FastAPI :8000<br/>REST · SSE · /mcp · assistant]
    worker[worker<br/>python -m app.worker]
    migrate[migrate<br/>alembic, one-shot]
    pg[(postgres<br/>app · provider)]
    vol[(documents<br/>volume)]
    mock[provider-mock<br/>FastAPI :4010<br/>/v1 contract · /_control]
  end
  gemini[Gemini API]

  browser -- "/ and /api (same origin, cookie)" --> nginx
  nginx -- "/api" --> api
  api -- "SQL (app db)" --> pg
  worker -- "SQL (app db)" --> pg
  migrate --> pg
  api -- "HTTP, bearer token" --> mock
  worker -- "HTTP, bearer token" --> mock
  mock -- "SQL (provider db)" --> pg
  api -- "reads, verifies" --> vol
  worker -- "writes, publishes" --> vol
  api -- "assistant loop" --> gemini
  api -- "MCP over HTTP (own /mcp)" --> api
```

- **A modular monolith plus a separate provider mock.** The application is one codebase and one
  image (`app/`), run as three processes:
  - `api` serves requests;
  - `worker` does background work;
  - `migrate` updates the schema, once per deploy.

  The mock (`provider_mock/`) is a separate app with its own database. It shares no code with
  the application.
- **Modules.** `app/` has one package per module:
  - `auth`, `trips`, `itinerary`, `pricing`, `providers`, `search`, `bookings`, `documents`,
    `events`, `assistant`;
  - each has routes (`api.py`), logic and transactions (`service.py`), tables (`models.py`)
    and API shapes (`schemas.py`);
  - `pricing` is pure functions with no IO.
- **One way to the provider.** Only `app/providers/` talks to the provider, over HTTP, through
  the public contract. The application never reads the mock's database or calls `/_control`.
  Only tests and demo scripts use `/_control`.

**Why a monolith:**
- Every guarantee here relies on one Postgres transaction covering several modules. For example,
  a booking status change, its history row and the trip's update event commit together.
- Microservices would turn each of those transactions into a distributed protocol (outbox,
  sagas) with no gain at this scale.
- The mock stays separate because it plays a third party: keeping it apart makes "only through
  the contract" something that can be checked, not just a convention.

## Data model in one paragraph

The **trip** has destinations, dates, travelers, a USD budget, members with roles, and one
`version`. The **itinerary items** belong to the trip. Each item holds the snapshot of the offer
it was added from, which is the estimate. The trip version covers both the trip fields and the
itinerary (ADR 0005).

The remaining history is **insert-only**, and database triggers reject UPDATE and DELETE:
- **booking attempts** and their **booking events** (ADR 0009);
- **documents** with their frozen snapshot, and **document events** (ADR 0013);
- **trip events**: the outbox for live updates (ADR 0014).

A record's current status is its latest event.

The only mutable rows are the worker's queues, `booking_work` and `document_work`, which hold the
schedule and the lease. The provider mock has its own tables: offers, bookings, idempotency
records and faults (ADR 0001).

**Money:**
- `Decimal` in Python and `NUMERIC(12,2)` in Postgres. In JSON it is a decimal string; the
  frontend formats it and never parses it to a float.
- Every amount must be whole cents, so sums are exact. The only rounded value is the budget
  percentage (half-up, two decimals).
- USD only. The budget splits spend into three buckets:
  - **confirmed**: booked;
  - **at risk**: a booking requested, outcome not yet known;
  - **estimate**: not booked.
- It reports the remaining budget both after confirmed spend and in the worst case (all three
  buckets).
- Alternatives turned down: floats, because sums drift; integer cents, because they work but
  every boundary needs a conversion and the provider sends decimal strings.

## Key flows

### Booking: commit first, then call, then reconcile

```mermaid
sequenceDiagram
  participant U as Editor (browser)
  participant A as api
  participant DB as Postgres
  participant P as Provider
  participant W as worker
  U->>A: GET booking-review
  A->>P: GET /offers/{id} (fresh terms)
  A-->>U: current revision + price (flags changes)
  U->>A: POST bookings {expected revision, expected price}
  A->>DB: lock the item row, return an existing active attempt (200) if there is one
  A->>DB: INSERT attempt (clientReference, Idempotency-Key, exact body) and event requesting, then COMMIT
  A->>P: POST /bookings (same key, same body)
  alt answer received
    P-->>A: 201/200 confirmed · pending · failed / 409 changed · unavailable / 429 · 503
    A->>DB: append event (status from the answer)
  else timeout / connection reset / off-contract answer
    A->>DB: append event unknown
  end
  A-->>U: attempt with its status
  loop until the outcome is known
    W->>P: GET /bookings/by-reference/{ref} (then replay same key + body if 404)
    W->>DB: append event (confirmed / failed / rejected / still uncertain)
  end
```

```mermaid
stateDiagram-v2
  direction LR
  state "open (not final)" as open {
    requesting --> not_accepted: 429 / 503
    requesting --> unknown: timeout · reset · 500 · off-contract body
    not_accepted --> unknown: retry times out
    unknown --> unresolved: N checks without evidence
  }
  open --> pending: provider shows the booking pending
  open --> confirmed: provider shows it confirmed
  open --> failed: provider shows it declined
  open --> rejected: 409 changed / unavailable, 404 (key never accepted)
  open --> failed_request: 400 / 401 (only from requesting or not_accepted)
  pending --> confirmed
  pending --> failed
  confirmed --> [*]
  failed --> [*]
  rejected --> [*]
  failed_request --> [*]
```

The transitions come from one pure function, `next_status(current, observation)` in
`app/bookings/transitions.py` (ADR 0008). `rejected` in the diagram stands for
`rejected_changed` and `rejected_unavailable`. Once an attempt is `unknown` or `unresolved`, a
429, 503, 400, 401 or timeout on a *replay* leaves it where it is: that answer is about the replay,
not the original request. Each answer from the provider is an *observation*, and only an
observation moves the status:
- Confirmed, failed and rejected are final.
- An uncertain attempt never becomes `failed` just because time passed.

When an attempt is uncertain, the worker first looks it up by client reference. References never
expire, but idempotency keys may expire after 7 days. Only if the lookup finds nothing does the
worker replay the same key with the identical body. A `requesting` attempt older than twice the
HTTP timeout means the api died mid-call, and it is reconciled the same way.

### Documents: snapshot, generate in the worker, publish once, verify on download

1. **Request** (an editor or the organizer):
   - The trip and itinerary are read in one REPEATABLE READ transaction and frozen as a JSON snapshot.
   - Asking again for identical content returns the same document instead of queueing another.
2. **Generate** (the worker):
   - It takes a lease and records `running`, then renders HTML from the snapshot with no transaction open.
   - It writes the file to `.tmp/`, fsyncs it and re-hashes the bytes on disk.
   - It then `os.link`s the file to a per-attempt name. A hard link refuses an existing name, so a published file can never be replaced.
   - Finally it records `ready` with the path, hash and size, in one transaction.
3. **Download** (any member): the file is read once, checked against the recorded hash and size,
   and only those bytes are served. A missing or changed file gives 409 and a `failed` event, and
   the document can be generated again.
4. **Worker crashes:**
   - before publishing, there is no ready document;
   - after publishing but before the commit, the file exists but nothing points to it; the lease expires, the attempt is retried, and the periodic check removes the orphan file.

### Live updates: outbox and SSE hints

- **Write:** every committed change to a trip's shared state appends a `trip_events` row in the same
  transaction. A per-trip lock is taken last and held until commit, so a trip's event ids become
  visible in order.
- **Stream:** `GET /api/trips/{id}/events` polls that table every second and streams *hints*
  (the kind of change and the id of what changed). The client refetches real state, and resumes
  with `Last-Event-ID` after reconnecting.
- **Access:** membership is re-checked on every poll. A member removed from the trip gets
  `revoked`, and the stream ends.

### Assistant: read-only MCP tools over real HTTP

1. `POST /api/trips/{id}/assistant` checks that the caller is a member of the trip.
2. It mints a short-lived bearer token for that user, then connects to its own `/mcp` endpoint as
   a real MCP client.
3. It runs a step-limited loop: the model, tool calls over MCP, the results back to the model.

The MCP server exposes exactly five read-only tools:
- `list_my_trips`
- `get_trip`
- `get_itinerary_and_budget`
- `search_options`
- `get_offer`

Each tool authorizes through the same function as the REST routes, so the assistant sees exactly
what its user may see.

The model sits behind an interface, with two implementations: `fake`, which is deterministic and
the default, and `gemini`. The reply lists every tool call. Evals check that every price and offer
id in an answer appears in a tool result.

## Key decisions and alternatives

| Decision | Chosen | Main alternatives rejected, and why | ADR |
|---|---|---|---|
| Shape | Modular monolith + separate mock | Microservices: the guarantees need single transactions | [0017](decisions/0017-modular-monolith-separate-provider-mock.md) |
| Persistence | Sync SQLAlchemy 2 + psycopg 3 | Async everywhere: new failure modes (lazy loads, missed awaits) for no measured need | [0004](decisions/0004-sync-sqlalchemy.md) |
| Concurrent edits | One trip `version`, conditional UPDATE, 409 with current state | Per-item versions: two valid edits can combine into an invalid trip. Locks: abandoned tabs block everyone. Last write wins: loses edits | [0005](decisions/0005-single-trip-version.md) |
| Sessions | Signed HttpOnly SameSite=Strict cookie + CSRF header | Bearer in localStorage: SSE and download links can't send it, and XSS could read it | [0006](decisions/0006-cookie-session-csrf.md) |
| Authorization | One `require_trip_role`, 404 for nonmembers, matrix test over every route and tool | Checks per service: easy to forget. 403 for nonmembers: confirms the trip exists | [0007](decisions/0007-single-authorization-dependency.md) |
| Booking outcomes | Evidence-only state machine; look up by reference, then replay | Timeout = failure: rebooks on a lost response. Replay first: unsafe once keys expire | [0008](decisions/0008-booking-state-machine-and-reconciliation.md) |
| History | Insert-only tables; triggers block UPDATE and DELETE | A mutable status column: history can be rewritten silently | [0009](decisions/0009-append-only-booking-history.md) |
| Duplicates | Lock the item row; one active attempt per item | Partial unique index: needs a mutable status. Client-side guard only: misses two editors | [0010](decisions/0010-one-active-attempt-per-item.md) |
| Background work | One worker, per-purpose tables leased with `SKIP LOCKED` | Redis and a task queue: a new service, and job state outside the database of record | [0011](decisions/0011-worker-loop-with-leases.md) |
| Search | Live, uncached, always 200 with a status, explained ranking | A cache: stale prices shown as current. A weighted score: hard to explain | [0012](decisions/0012-search-live-ranked-status.md) |
| Documents | Frozen snapshot, worker, link-once publish, verified downloads | Render on download: no stated moment. Rename (`os.replace`): can overwrite silently | [0013](decisions/0013-documents-snapshot-worker-publish.md) |
| Live updates | `trip_events` outbox, polled SSE, per-trip ordering lock | LISTEN/NOTIFY: lost while nobody listens. WebSockets: updates flow one way only | [0014](decisions/0014-trip-events-outbox-sse.md) |
| Assistant | `mcp` over HTTP, manual tool loop, model behind an interface | Services called directly as tools: not MCP. In-memory transport: skips the real auth boundary | [0015](decisions/0015-assistant-mcp-tool-loop.md) |
| Frontend | React SPA behind same-origin nginx, types from the app's OpenAPI | Separate origin with CORS: weakens Strict cookies. Hand-written types: drift silently | [0016](decisions/0016-frontend-spa-same-origin.md) |
| Provider mock | Own process and database, stored faults, commit-then-drop | In-memory: loses bookings on restart. A network proxy: can't commit, then drop the answer | [0001](decisions/0001-provider-mock-design.md)–[0003](decisions/0003-serialize-booking-requests.md) |
| Money | `Decimal` / `NUMERIC(12,2)`, whole cents, strings in JSON | Floats: sums drift. Integer cents: conversions at every boundary | [0019](decisions/0019-money-with-storable-amount-limit.md) |

## Failure model

| What goes wrong | What the system does | Demo |
|---|---|---|
| Provider commits a booking, the answer is lost | `unknown`, counted at risk; the worker finds it by reference, giving `confirmed` and one booking | `demo-lost-response` |
| Double click, two editors, two tabs | One attempt (the later requests get it back), one provider booking | `demo-no-duplicates` |
| Provider busy (429) or down (503) on booking | `not_accepted`, nothing booked; the worker retries the same key and body after Retry-After | `demo-no-duplicates` |
| The api dies between commit and provider call | A `requesting` attempt older than twice the timeout is reconciled like `unknown` | (tests: `test_stale_requesting_*`) |
| Price or availability changed since review | `rejected_changed` / `rejected_unavailable`, nothing booked; the user confirms the new terms | `demo-price-change` |
| Two people save from the same version | The second gets 409 with the current state, and nothing is lost | `demo-edit-conflict` |
| A viewer or outsider calls the API directly | 403 below the role, 404 for nonmembers, on REST, SSE, downloads and MCP | `demo-permissions` |
| A supplier fails or is slow; the whole provider is down | `partial` naming the supplier; `failed` with the reason and retry time | `demo-supplier-down` |
| The worker is stopped, crashes mid-generation, or a file is damaged | The document stays queued; a crash never publishes half a file; damage is refused and regenerated | `demo-document-recovery`, crash tests |
| A member is removed while their stream is open | `revoked`, and the stream ends | (test: `test_stream_closes_when_member_is_removed`) |
| The model fails or times out | 503 `ASSISTANT_UNAVAILABLE` / `ASSISTANT_TIMEOUT`, with the reason; nothing is changed | (assistant tests) |

## Known limitations and next steps

- **Single host for documents.** Files live on a shared local volume. Deploying across hosts needs
  object storage with the same publish-once rule (see
  [Proposed deployment](../README.md#proposed-deployment)).
- **Polling.** SSE streams and the worker poll Postgres; that's fine at this scale.
  `LISTEN/NOTIFY` as a wake-up signal (the table stays the source of truth) would cut latency and load.
- **No merge or presence.** Conflicts are refused and the user reapplies the change. That's
  correct, but more work for the user than a merge would be.
- **Unresolved bookings need a person.** After N checks an attempt waits for **Check again**.
  Next would be an alert when an attempt becomes unresolved, plus an operator view.
- **Simplified domain.** Three destinations matched by exact name; simple schedule rules; HTML
  documents only; no cancellation, because the contract says none is required.

The full list is in the [README](../README.md#known-limitations).
