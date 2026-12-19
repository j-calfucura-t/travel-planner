"""The attempt state machine as a pure function: the plan's outcome table, row by row."""

import pytest

from app.bookings.transitions import ACTIVE, CLOSED, STATUSES, Observation, next_status

OPEN_BEFORE_ANY_ANSWER = ["requesting", "not_accepted"]


@pytest.mark.parametrize(
    ("observation", "expected"),
    [
        (Observation("accepted", "pending"), "pending"),
        (Observation("accepted", "confirmed"), "confirmed"),
        (Observation("accepted", "failed"), "failed"),
        (Observation("rejected_changed"), "rejected_changed"),
        (Observation("rejected_unavailable"), "rejected_unavailable"),
        (Observation("conflict"), "unknown"),  # adopt the existing booking via by-reference
        (Observation("not_accepted"), "not_accepted"),
        (Observation("request_error"), "failed_request"),
        (Observation("unknown"), "unknown"),
    ],
)
@pytest.mark.parametrize("current", OPEN_BEFORE_ANY_ANSWER)
def test_outcome_table_from_a_request_with_no_answer_yet(
    current: str, observation: Observation, expected: str
) -> None:
    assert next_status(current, observation) == expected


@pytest.mark.parametrize("current", ["unknown", "unresolved"])
@pytest.mark.parametrize("kind", ["not_accepted", "request_error", "unknown"])
def test_503_after_unknown_stays_unknown(current: str, kind: str) -> None:
    """A replay that was not processed says nothing about the original request."""
    assert next_status(current, Observation(kind)) == current  # type: ignore[arg-type]


@pytest.mark.parametrize("current", ["unknown", "unresolved"])
def test_uncertain_attempts_resolve_from_provider_answers(current: str) -> None:
    assert next_status(current, Observation("accepted", "confirmed")) == "confirmed"
    assert next_status(current, Observation("rejected_changed")) == "rejected_changed"


def test_pending_changes_only_with_a_provider_booking_status() -> None:
    assert next_status("pending", Observation("accepted", "confirmed")) == "confirmed"
    assert next_status("pending", Observation("accepted", "pending")) == "pending"
    for kind in ["rejected_changed", "not_accepted", "request_error", "unknown", "conflict"]:
        assert next_status("pending", Observation(kind)) == "pending"  # type: ignore[arg-type]


@pytest.mark.parametrize("final", sorted(CLOSED | {"confirmed"}))
@pytest.mark.parametrize(
    "observation",
    [
        Observation("accepted", "confirmed"),
        Observation("accepted", "failed"),
        Observation("unknown"),
    ],
)
def test_provider_outcomes_never_reverse(final: str, observation: Observation) -> None:
    assert next_status(final, observation) == final


def test_every_status_is_either_active_or_closed() -> None:
    assert ACTIVE | CLOSED == STATUSES
    assert not ACTIVE & CLOSED
    assert "confirmed" in ACTIVE and "unresolved" in ACTIVE and "failed" in CLOSED
