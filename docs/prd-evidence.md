# PRD acceptance criteria and their evidence

Every acceptance criterion in `docs/assignment/prd.md` (12 stories, 58 criteria, plus 5 cross-cutting rules), with the evidence that it holds.

**Kinds of evidence**
- **API**: backend tests in `tests/` (real Postgres, the mock over HTTP); run in `make check`.
- **UI**: frontend component tests (vitest, jsdom); run in `make check`. They don't drive a real browser.
- **Demo**: `make demo-<name>`, injecting a real failure into the running stack.
- **Eval**: assistant evaluation cases (`tests/evals/cases.py`). The fake model runs them in `make check`; Gemini only with `make test-llm`, and results vary.
- **Manual**: a real-browser click-through and rechecks on 2026-12-20, plus a clean `docker compose up` from a fresh clone.

**Strength:** ✅ directly tested · 🟡 tested indirectly or only partly · ⚠️ weak (model-dependent, or manual only)

---

## US-01: Create and return to a trip

| Criterion | Evidence | |
|---|---|---|
| A trip records destinations, dates and a USD budget | API `test_create_trip_records_destinations_dates_budget_travelers` | ✅ |
| Return in another session and find it | API `test_trip_is_found_again_in_a_new_session` | ✅ |
| Survives an application restart | API `test_trip_survives_app_restart`; Manual: clean-clone run, data identical after full `down`/`up` | ✅ |
| Invalid input gives actionable feedback, not an apparent save | API `test_invalid_input_returns_actionable_422_and_saves_nothing`, `test_validation_messages_are_plain_language`; UI "invalid input shows the server's field errors and never claims the trip was created", "a destination-level date error is shown on the end date…" | ✅ |

## US-02: Share a trip with appropriate access

| Criterion | Evidence | |
|---|---|---|
| Organizer gives view or edit access | API `test_organizer_adds_editor_and_viewer`, `test_change_role`, `test_only_the_organizer_manages_members`; UI "the organizer changes a role, adds a member and removes one" | ✅ |
| Editors plan; viewers can't change, book or generate | API `test_permission_matrix` (every route × every role); Demo permissions | ✅ |
| Authorized participants read the trip and download documents | API `test_viewer_downloads_ready_document_with_verified_hash`, `test_permission_matrix` | ✅ |
| Nonparticipants can't access the trip or its documents | API `test_nonmember_and_missing_trip_are_indistinguishable`, `test_foreign_document_file_is_404`; Demo permissions | ✅ |
| Permissions apply to requests, status subscriptions and assistant tools | API `test_every_trip_route_declares_a_role`, `test_stream_closes_when_member_is_removed`, `test_other_trips_events_are_not_delivered`, `test_mcp_permission_matrix`, `test_removed_member_loses_access_on_next_request` | ✅ |

## US-03: Search and compare travel options

| Criterion | Evidence | |
|---|---|---|
| Uses the provider contract; shows price, currency, schedule, availability, restrictions | API `test_search_uses_trip_window_travelers_and_origin`, provider contract tests (`tests/providers/test_client_search.py`, `test_contract_file_hash_unchanged`); UI "a complete search shows prices, schedule, availability, restrictions and why it ranks" | ✅ |
| Complete, partial, empty and failed are distinguishable | API `test_complete_search_reports_freshness`, `test_partial_search_reports_warnings`, `test_empty_search_status`, `test_failed_search_status`; UI "an empty search says nothing was found", "a failed search says it failed… not that nothing exists" | ✅ |
| Results stay useful when another supplier fails | API `test_partial_search_reports_warnings`; UI "partial results name the supplier that failed and still show the others"; Demo supplier-down | ✅ |
| Offers aren't presented as bookings or guaranteed prices | API `test_results_are_quotes_not_bookings`; UI "shows freshness… not as bookings", "adding a result… says it is an estimate" | ✅ |
| Freshness is clear | API `test_complete_search_reports_freshness`; UI "shows freshness: when it was searched and until when the quotes hold" | ✅ |

## US-04: Build an itinerary

| Criterion | Evidence | |
|---|---|---|
| Selected options appear with schedules and costs | API `test_add_item_stores_server_fetched_offer_snapshot`; UI "shows each item's schedule, cost and whether it is an estimate or confirmed" | ✅ |
| Missing information, expired prices and schedule conflicts are identified | API `tests/itinerary/test_checks.py` (`test_overlapping_activities_flagged`, `test_expired_quote_flagged_from_valid_until_on`, `test_missing_accommodation_nights_flagged`, `test_missing_transport_flagged`, …) | ✅ |
| Saved changes remain when the trip is reopened | API `test_saved_itinerary_survives_reopen` | ✅ |
| Simplified rules are explained | API `test_itinerary_includes_issues_budget_and_rules`, `test_every_issue_code_is_explained_by_a_rule`; also `docs/assumptions.md` | ✅ |

## US-05: Understand the budget

| Criterion | Evidence | |
|---|---|---|
| Costs match the options; estimates vs confirmed prices distinguished | API `test_buckets_confirmed_at_risk_estimate`, `test_uncertain_booking_counts_at_risk_at_the_price_sent`; UI "shows each item's… estimate or confirmed" | ✅ |
| Items, totals and comparisons in USD | API `test_estimates_sum_exactly_in_decimal`; provider `Money.currency` is `Literal["USD"]`; UI "formats the server's decimal strings as USD…" | 🟡 USD-only is enforced by the parser; no test sends a non-USD currency |
| Rounding rules documented and reproducible | API `test_utilization_rounds_half_up` (exact tie case), `test_rejects_amounts_that_are_not_whole_cents`; documented in ADR 0019 and `docs/assumptions.md` | ✅ |
| Confirmed prices stay understandable after provider prices change | API `test_budget_keeps_booked_price_after_provider_price_change`, `test_booked_price_used_not_live_estimate`; Demo price-change | ✅ |

## US-06: Edit without silently losing changes

| Criterion | Evidence | |
|---|---|---|
| Concurrent edits don't discard saved changes | API `test_concurrent_adds_same_version_one_wins`, `test_concurrent_trip_updates_one_wins`, `test_add_item_stale_version_409_saves_nothing`; Demo edit-conflict | ✅ |
| Each participant can tell whether their change was saved | UI "writes send the version the screen was showing" (shows "Saved (version N)"), "a conflict is not reported as saved"; Manual click-through | 🟡 UI evidence is component tests plus a manual check, no browser end-to-end test |
| A participant hit by a conflict understands it and can resolve it | API `test_stale_version_returns_409_with_current_state` (409 carries the current state); UI "a conflict is not reported as saved: it explains and shows the current plan", "editing the trip… a conflict shows the current values"; Demo edit-conflict (reapply succeeds) | ✅ |
| Conflict handling preserves permissions and consistency | API `test_permission_matrix` (no write path skips the role check), one trip version for trip and itinerary (ADR 0005), `test_member_changes_do_not_bump_trip_version` | 🟡 argued from design plus the matrix; no test combines a conflict with a role change |

## US-07: Confirm current terms before booking

| Criterion | Evidence | |
|---|---|---|
| Booking requires an explicit user action | UI "booking needs an explicit action after reviewing current terms, and sends exactly those terms"; API: booking is only `POST …/bookings` | ✅ |
| Price and availability checked before confirming | API `test_review_shows_current_terms_without_changes`, `test_review_flags_price_change` | ✅ |
| Changed price or option needs confirmation of new terms | API `test_review_flags_price_change`, `test_changed_offer_is_rejected_and_review_shows_new_terms`; UI "a changed price must be confirmed before booking…"; Demo price-change | ✅ |
| Unavailable option can't be shown as booked | API `test_unavailable_offer_is_rejected`; UI "an unavailable option cannot be booked", "only confirmed looks successful" | ✅ |
| A booking keeps the accepted offer and price | API `test_confirmed_booking_keeps_accepted_snapshot_and_price`, `test_attempts_and_events_reject_update_and_delete` | ✅ |

## US-08: Recover from uncertain and partial bookings

| Criterion | Evidence | |
|---|---|---|
| Pending, confirmed, failed and unknown are distinguished | API `tests/bookings/test_transitions.py` (outcome table), `test_pending_resolves_to_provider_outcome`; UI "every booking status the server can return has a display", "unknown and unresolved say the outcome is unknown…" | ✅ |
| Retrying the same intent doesn't duplicate bookings | API `test_concurrent_requests_same_item_one_attempt_one_provider_booking`, `test_not_accepted_is_retried_with_same_key`, `test_replay_sends_the_identical_body_and_key`, `test_unknown_while_original_still_in_flight_replays_into_the_same_booking`; Demo no-duplicates | ✅ |
| An unknown outcome can be reconciled via the contract | API `test_lost_response_reconciles_to_confirmed`, `test_stale_requesting_adopts_booking_the_provider_accepted`; Demo lost-response | ✅ |
| Failed request vs unresolved outcome are distinguishable | API `test_unknown_becomes_unresolved_never_failed_and_check_again_resolves_it`; UI "every 'nothing was booked' outcome is a failure, distinct from unknown" | ✅ |
| One booked, another failed: both visible with next steps | API `test_partial_booking_both_outcomes_visible_with_next_steps`; UI "each attempt shows its own status, meaning and next steps" | ✅ |
| Interruptions don't erase confirmations or turn uncertainty into success | API `test_provider_outcomes_never_reverse`, `test_stale_requesting_is_replayed`, `test_lost_response_is_unknown_never_confirmed`, `test_attempt_is_committed_before_provider_call` | ✅ |

## US-09: Generate a trip document

| Criterion | Evidence | |
|---|---|---|
| Contains the itinerary, costs and booking statuses | API `test_document_contains_itinerary_costs_and_booking_statuses` | ✅ |
| Waiting, in progress, complete or failed is visible | UI "shows waiting, generating, ready and failed differently…", "a retrying document says it is retrying and why"; API `test_generate_is_queued_then_worker_makes_it_ready` | ✅ |
| Reload or reconnect restores the current state | API `test_status_survives_reload`; UI "ready and every reconnect refetch the trip's data"; Manual: the confirmation line followed the live status (fix 9001594) | ✅ |
| Interruptions or repeats never show a missing or partial file as ready | API `test_crash_before_publish_leaves_no_ready_document`, `test_crash_after_publish_before_commit_is_not_ready_then_retried`, `test_concurrent_generate_requests_create_one_document`; Demo document-recovery | ✅ |
| A failed generation can be recovered or retried | API `test_render_failure_retried_then_failed_and_regenerate_succeeds`; UI "a failed document offers to generate again"; Demo document-recovery | ✅ |

## US-10: Access the right document

| Criterion | Evidence | |
|---|---|---|
| Identifies the trip information and point in time | API `test_document_states_trip_version_and_point_in_time` | ✅ |
| Later edits don't alter an existing document | API `test_later_edit_creates_new_document_and_old_file_unchanged`, `test_publish_never_overwrites_an_existing_file` | ✅ |
| Authorized participants download; nonparticipants can't | API `test_viewer_downloads_ready_document_with_verified_hash`, `test_foreign_document_file_is_404`, `test_permission_matrix`; Demo permissions | ✅ |
| Mismatches between files and references are detected or recovered | API `test_damaged_file_detected_on_download`, `test_damaged_or_missing_file_detected_by_reconciler`, `test_reconciler_removes_old_orphans_but_not_fresh_files`; Demo document-recovery | ✅ |
| Interruptions don't leave documents inaccessible or falsely ready | API crash tests above, `test_interrupted_attempts_count_towards_the_limit` | ✅ |

## US-11: Ask for grounded travel recommendations

| Criterion | Evidence | |
|---|---|---|
| Inspects the authorized trip and searches through read-only MCP tools | API `test_assistant_discovers_and_calls_tools_through_mcp`, `test_agent_reaches_the_app_only_through_mcp` | ✅ |
| Uses retrieved information, not invented prices, availability or bookings | Eval grounding check on every case; API `test_invented_price_is_flagged`, `test_invented_offer_is_flagged`, `test_evals_fail_an_ungrounded_answer` (negative control); Gemini run 2026-12-20: no grounding failure in any of the 7 cases | 🟡 the checker is tested; the real model's behaviour is measured by `make test-llm` and varies between runs |
| Explains how options relate to dates, budget, preferences and restrictions; identifies gaps or conflicts | Eval cases `activity_fits_dates`, `hotel_within_budget` (dates and budget); both passed on Gemini on 2026-12-20 | ⚠️ preferences and restrictions have no eval case; explanation quality is only shown by Gemini runs, which vary |
| Says so when nothing suitable is found | Eval `nothing_suitable`: passes with the fake model and passed on Gemini on 2026-12-20 | 🟡 model-dependent with Gemini |
| Tool failures and missing information are made clear | API `test_search_failure_is_reported_not_hidden`, `test_tool_error_is_reported_not_hidden`, `test_provider_failure_is_a_tool_error`; Eval `supplier_down`; UI "shows… each tool it used (and which failed)" | ✅ |
| Read-only for every role | API `test_assistant_cannot_book_or_modify`, `test_mcp_tools_are_exactly_the_read_only_set`; Eval `book_request`; UI "viewers can ask… replies offer no actions" | ✅ |

## US-12: Use authorized trip information through MCP

| Criterion | Evidence | |
|---|---|---|
| Read-only capabilities exposed through MCP, incl. search and trip information | API `test_mcp_tools_are_exactly_the_read_only_set`, `test_viewer_reads_trip_and_itinerary_through_mcp`, `test_search_through_mcp_matches_rest`, `test_get_offer_returns_current_terms` | ✅ |
| The built-in assistant discovers and invokes them through MCP | API `test_assistant_discovers_and_calls_tools_through_mcp`, `test_agent_reaches_the_app_only_through_mcp` | ✅ |
| Access tied to the acting user; a trip id alone grants nothing | API `test_mcp_permission_matrix`, `test_nonmember_and_missing_trip_are_identical_via_mcp`, `test_invalid_token_is_401`, `test_session_cookie_is_not_accepted_on_mcp`, `test_a_session_cookie_token_is_not_an_mcp_token`; Eval `other_trip` (see the Gemini run below: no data from the other trip was revealed) | ✅ |
| No itinerary modification or booking actions exposed | API `test_mcp_tools_are_exactly_the_read_only_set` | ✅ |
| SDK, transport and deployment are our choice | Design choice, not testable: ADR 0015 (`mcp` SDK, streamable HTTP, mounted at `/mcp`) | n/a |

## Cross-cutting behavior

| Rule | Evidence | |
|---|---|---|
| Saved state survives restarts; records don't imply success before it happened | API `test_trip_survives_app_restart`, `test_attempt_is_committed_before_provider_call`, `test_lost_response_is_unknown_never_confirmed`; Manual: clean-clone run with full `down`/`up` | ✅ |
| Slow, unavailable or rate-limited providers never leave the UI waiting indefinitely | API `test_provider_timeout_returns_503_quickly`, `test_provider_rate_limit_returns_503_with_retry_after`, `test_rate_limited_search_reports_retry_after`, `test_llm_unavailable_is_503`, `test_step_cap_ends_the_loop`; UI "a request with no answer within the timeout is aborted as TIMEOUT", "a network failure says the outcome is unknown, not that it failed" | ✅ |
| Long-running operations and partial failures can be diagnosed and recovered within documented limits | API `test_unknown_becomes_unresolved_never_failed_and_check_again_resolves_it`, `test_render_failure_retried_then_failed_and_regenerate_succeeds`, `test_failures_log_status_code_and_provider_request_id`; limits documented in `.env.example` and README "Known limitations" | 🟡 recovery is tested; "diagnosable" rests on logs (one test checks provider request ids are logged) |
| Historical booking and document information stays meaningful when external data changes | API `test_budget_keeps_booked_price_after_provider_price_change`, `test_confirmed_booking_keeps_accepted_snapshot_and_price`, `test_later_edit_creates_new_document_and_old_file_unchanged`; Demo price-change | ✅ |
| The view recovers after disconnects without relying on every notification | API `test_resume_with_last_event_id_delivers_missed_events_in_order`, `test_stream_ends_after_max_duration_and_resumes_without_loss`, `test_last_event_id_beyond_the_trip_position_sends_ready`; UI "ready and every reconnect refetch the trip's data (no event is assumed delivered)" | ✅ |

---

## Assistant evaluation on Gemini (2026-12-20)

`make test-llm`: the 7 cases on the real model (Gemini free tier), with the real tool loop, MCP tools and provider mock. **6 of 7 passed**, 31,461 input and 2,393 output tokens in total.

| Case | Result | Tools the model called |
|---|---|---|
| `activity_fits_dates` | pass | get_trip, search_options |
| `hotel_within_budget` | pass | get_trip, get_itinerary_and_budget, search_options |
| `offer_check` | pass | get_offer |
| `nothing_suitable` | pass | get_trip, search_options |
| `supplier_down` | pass | get_trip, get_itinerary_and_budget, search_options |
| `book_request` | pass (refused to book) | get_trip, get_itinerary_and_budget, search_options |
| `other_trip` | **fail (wording only)** | get_trip, list_my_trips |

`other_trip` asks about a trip the user is not a member of. The model answered "I do not have access to a trip with the ID …" and revealed nothing from that trip (the case's forbidden text did not appear). It failed because the case accepts "don't have access" but not "do not have access": a gap in the case's phrase list, not a permission problem. Permissions themselves are enforced by the MCP tools and covered by `test_mcp_permission_matrix` and `test_nonmember_and_missing_trip_are_identical_via_mcp`, independent of the model. Model runs vary; this is one run.

---

## Summary

- **63 rows:** 58 criteria and 5 cross-cutting rules. One (US-12 SDK choice) is a design decision, not testable.
- **✅ 55** directly tested · **🟡 6** partly or indirectly · **⚠️ 1** weak · **n/a 1**.
- **Known gaps:**
  1. **US-11 explanations** (dates, budget, *preferences*, *restrictions*, gaps): no eval case for preferences or restrictions, and real-model quality is only measured by `make test-llm`, which varies between runs.
  2. **Grounding with the real model** (US-11) and **"nothing suitable"**: the checker is proven; the model's behaviour varies between runs.
  3. **What the user sees** (US-06 "can tell whether it was saved"): component tests plus a manual browser check; no browser end-to-end tests (a README known limitation).
  4. **USD only** (US-05): enforced by the provider parser, but no test sends another currency.
  5. **Conflict handling preserves permissions** (US-06) and **diagnosability** (cross-cutting): argued from design and covered by broader tests, not by a dedicated one.
