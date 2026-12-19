# Assumptions and open questions

Ambiguities in the PRD or the provider contract, and how this implementation interprets them.
Format: **topic** — ambiguity → interpretation (where enforced / tested).

## Provider contract (openAPI.json)
- **"Returned options must fit the requested party and date window"** — does "fit" mean equal travelers or at least? → offer `travelers` must equal the requested party size; offer start and end destination-local dates must both fall within [startsOn, endsOn]. _(to confirm while building the mock)_
- **Semantic body equality for idempotency** — what counts as "different"? → compare canonical JSON (sorted keys, normalized whitespace); any value difference, including `expectedPrice.amount`, is a conflict.
- **404 on by-reference while a create is in flight** → the app treats it as "not yet visible", never as proof of rejection; reconciliation replays the POST with the same key and body.
- **Per-supplier rate limit inside a multi-supplier search** → reported as a `RATE_LIMITED` warning in a partial result; 429 only for a single-supplier query where that supplier is rate-limited.
- **Pending → terminal timing** → mock-controlled (configurable delay per fixture or via `/_control`).
- **Retry-After on 503** — not specified → app uses its own bounded backoff for 503, honors Retry-After only on 429.

## Product (prd.md)
- **Participants** — added by selecting seeded test identities; no invitations.
- **Schedule conflicts** — simplified rules: overlapping time ranges among activities, accommodation gaps/overlaps within trip dates, transport arriving after an item at the destination starts. Times compared as instants (offsets respected).
- **Multiple destinations** — supported as an ordered list; search runs per destination; no route optimization.

## Open questions
- (add as discovered)
