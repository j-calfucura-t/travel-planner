# 0005 — Optimistic concurrency on a single trip version

- Status: accepted
- Date: 2026-12-19

## Context
prd.md US-06: several participants edit the same trip, and no one's change may be silently
overwritten. CLAUDE.md: "Itinerary writes require `expected_version`; mismatch returns 409 with
current state." Trip fields and itinerary items interact: dates, travelers and destinations
change which items are valid.

## Decision
One integer `trips.version` covers trip fields and the itinerary. Every write sends
`expected_version`, and `bump_version` runs `UPDATE trips SET version = version + 1 WHERE id = :id
AND version = :expected RETURNING version` inside the write's transaction. No row means 409
`VERSION_CONFLICT` with the current state, and nothing else is saved. Member changes and
booking/document status do not bump the version.

## Alternatives considered
- **A version per item or per section**: two edits that are each valid can combine into an
  invalid trip (e.g. the organizer shortens Lisbon while an editor adds a Lisbon activity on the
  dropped day). Per-item versions also say nothing about order or about removals.
- **Pessimistic locks / edit sessions**: a lock held across a browser session needs expiry and
  takeover rules, and an abandoned tab blocks everyone.
- **Last write wins, or merging**: last write wins loses edits, which US-06 forbids. Field merging
  is complex, and its results are hard to explain to users.

## Consequences
- Guarantees: of N concurrent writes on the same version, exactly one commits. The others get 409
  with the state to review. The conditional UPDATE also takes the trip row lock, so the rest of
  the write (positions, party-size check) runs serialized.
- Limitations: unrelated edits also conflict (an editor adding a hotel conflicts with the
  organizer renaming the trip). The client refetches and reapplies; acceptable at trip scale.
  Provider fetches happen before the check, so a losing add wasted one getOffer call.
- Verified by: `test_concurrent_trip_updates_one_wins`, `test_stale_version_returns_409_with_current_state`,
  `test_concurrent_adds_same_version_one_wins`, `test_add_item_stale_version_409_saves_nothing`,
  `test_remove_item_with_stale_version_is_409`, `test_member_changes_do_not_bump_trip_version`.
