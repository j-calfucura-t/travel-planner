# Assumptions and open questions

Ambiguities in the PRD or the provider contract, and how this implementation interprets them.
Format: **topic** — ambiguity → interpretation (where enforced / tested).

## Provider contract (openAPI.json)
- **"Returned options must fit the requested party and date window"** — does "fit" mean equal travelers or at least? → offer `travelers` must equal the requested party size; offer start and end destination-local dates (in the offer's own UTC offset) must both fall within [startsOn, endsOn]. _(to confirm while building the mock)_
- **Semantic body equality for idempotency** — what counts as "different"? → compare canonical JSON (sorted keys, normalized whitespace); any value difference, including `expectedPrice.amount`, is a conflict.
- **404 on by-reference while a create is in flight** → the app treats it as "not yet visible", never as proof of rejection; reconciliation replays the POST with the same key and body.
- **Replay rejected with 409 OFFER_CHANGED / OFFER_UNAVAILABLE** → proof the key was never accepted (the contract resolves the key before checking terms) → attempt becomes `rejected_*`, not `failed`.
- **429 / 503 on POST /bookings** → the contract states no booking is created → attempt is `not_accepted` (not `unknown`); retry with the same key and body is safe. Only transport errors, timeouts and statuses outside the contract (500/502/504) produce `unknown`.
- **IDEMPOTENCY_CONFLICT / REFERENCE_CONFLICT received by the app** → indicates an app bug or a prior accepted request; the app looks up by reference and adopts the existing booking instead of reporting failure.
- **clientReference scope** — "unique within the caller's dataset" vs "unique for the lifetime of the mock dataset" → the mock enforces uniqueness per caller for the lifetime of its DB; the app uses `tp-<uuid>` references so resetting the app DB alone never collides.
- **Expiry boundary** → acceptance is rejected when `now >= validUntil` (inclusive), per the `validUntil` description.
- **New revision with identical terms** — revision changes whenever `validUntil` changes, so a refreshed quote always has a new revision → the app re-uses it without asking the user again if price, schedule, travelers and availability are identical; any other difference requires explicit confirmation (US-07 asks for confirmation only when price or option change).
- **Per-supplier rate limit inside a multi-supplier search** → reported as a `RATE_LIMITED` warning in a partial result; 429 only for a single-supplier query where that supplier is rate-limited.
- **Pending → terminal timing** → mock-controlled (configurable delay per fixture or via `/_control`), resolved lazily on read against the mock clock so it survives restarts.
- **Retry-After on 503** — not specified → app uses its own bounded backoff for 503, honors Retry-After on 429.
- **Validation and auth errors in the mock** → always the contract `Error` shape with `requestId`: validation 400 BAD_REQUEST (not FastAPI's 422), missing/invalid token 401.
- **Optional fields** → omitted, never `null` (`origin`, `providerId`, `failure`, `restrictions`), in both requests and responses.

### Provider mock implementation (fixtures documented in `provider_mock/fixtures/catalog.json`)
- **Offer identity encodes party size** — `GET /offers/{offerId}` has no travelers parameter → ids are `{fixture}-p{travelers}` with fixed schedules; price covers the whole party (per traveler, or rooms × local nights). _(test_offers.py::test_price_covers_whole_party_and_stay)_
- **Only accepted requests bind a key or reference** — a rejected request (409/404) records nothing, so reusing its key or reference is evaluated afresh. _(test_rejected_request_does_not_record_key, test_reference_of_rejected_request_can_be_reused)_
- **Unavailable vs changed** — an offer that is unavailable and also has a new revision returns `OFFER_UNAVAILABLE` (the more actionable answer). _(test_concurrent_last_unit_one_booked_one_unavailable)_
- **Known supplier without the category** → 200, empty, `partial=false` (it was queried and has no matches). _(test_known_supplier_without_the_category_returns_empty_complete)_
- **Unavailable offers appear in search** with `available=false`, so availability can be shown. _(test_unavailable_offers_are_listed_as_unavailable)_
- **Inventory is per offer instance** — each booking takes one unit; reaching zero sets `available=false` and bumps the revision.
- **Retention** — idempotency keys and references are never purged (satisfies "at least seven days" and "lifetime of the dataset"); only `/_control/reset` clears them.
- **405** — status 405 with `code: BAD_REQUEST`; the contract's error enum has no method-not-allowed value.
- **Supplier time budget** — `MOCK_SUPPLIER_TIMEOUT_MS`; a slower simulated supplier becomes a `PROVIDER_TIMEOUT` warning. Suppliers are treated as queried in parallel (the response waits for the slowest one within budget). _(test_supplier_slower_than_budget_becomes_timeout_warning)_
- **Failure codes of failed bookings** — free strings (e.g. `SUPPLIER_DECLINED`); the contract only requires non-empty.
- **(new) Over-long or empty path identifiers** — the GET operations define no 400 response → they return 404 ("no visible record"). The `Idempotency-Key` header stays 400, which `createBooking` allows. _(test_overlong_identifier_returns_404)_
- **(new) Unexpected server errors stay 500** — not remapped to 503, because the contract says 503 creates no booking, and a crash after commit would make that a lie. The app treats 500 as `unknown`.
- **(new) Booking-level faults** — `/_control/operations/{operationId}` uses the contract's operationIds; `commit_then_reset` and `commit_then_hang` apply to `createBooking` only.

## Product (prd.md)
- **Participants** — added by selecting seeded test identities; no invitations. The creator is the single organizer; the organizer cannot be removed or demoted.
- **Who edits what** — organizer edits trip fields (destinations, dates, travelers, origin, budget) and members; editors edit the itinerary, request bookings and generate documents. Trip fields and itinerary share one `version`; booking and document status changes do not bump it.
- **Travelers and origin** — the PRD lists destinations, dates and budget only, but provider search requires `travelers` and (for transport) `origin` → trips also record a party size (1–20) and a home origin. Transport between destinations uses the previous destination as origin. Changing travelers flags existing items as mismatched.
- **Dates** — each destination has its own date window; the last date is the departure day (so a stay checking out that day fits the search window).
- **Schedule conflicts** — simplified rules: overlapping time ranges among activities, accommodation gaps/overlaps within trip dates, transport arriving after an item at the destination starts. Times compared as instants (offsets respected).
- **Multiple destinations** — supported as an ordered list; search runs per destination; no route optimization.
- **Removing a booked item** — an itinerary item with a pending, unknown or confirmed booking cannot be removed (409 with explanation); the booking stays visible.
- **Budget** — three buckets: confirmed, at risk (pending / unknown / unresolved at the booked price), estimate (unbooked, last quote). Comparison shows confirmed and worst case.
- **One booking per item** — at most one active attempt per itinerary item; a second request returns the existing attempt.
- **Document format** — self-contained HTML (downloadable, printable); PDF not provided.

## Open questions
- **Deadline length** — plan assumes 2 working days; a third day, if available, goes to presentation.
- **Toolchain** — `uv` and `node` are not installed on the dev machine (only Docker). Install them, or run all `make` targets inside containers?
