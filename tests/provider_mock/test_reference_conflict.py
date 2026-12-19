"""clientReference uniqueness and REFERENCE_CONFLICT (openAPI.json createBooking)."""

import httpx
import pytest

from tests.provider_mock.helpers import (
    ACTIVITY,
    HOTEL,
    booking_body,
    bookings_in_mock,
    current_offer,
    new_key,
    new_ref,
    post_booking,
)

pytestmark = pytest.mark.integration


def test_new_key_with_accepted_reference_returns_409_reference_conflict(
    provider: httpx.Client,
) -> None:
    body = booking_body(current_offer(provider, HOTEL))
    first = post_booking(provider, body, new_key())

    second = post_booking(provider, body, new_key())

    assert first.status_code == 201, first.text
    assert second.status_code == 409, second.text
    assert second.json()["code"] == "REFERENCE_CONFLICT"


def test_reference_conflict_creates_no_booking(
    provider: httpx.Client, control: httpx.Client
) -> None:
    ref = new_ref()
    first = post_booking(provider, booking_body(current_offer(provider, HOTEL), ref), new_key())
    assert first.status_code == 201, first.text

    other_offer = booking_body(current_offer(provider, ACTIVITY), ref)
    conflict = post_booking(provider, other_offer, new_key())

    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["code"] == "REFERENCE_CONFLICT"
    lookup = provider.get(f"/bookings/by-reference/{ref}")
    assert lookup.status_code == 200
    assert lookup.json()["id"] == first.json()["id"]
    assert lookup.json()["offer"]["id"] == HOTEL
    assert len(bookings_in_mock(control)) == 1


def test_reference_of_rejected_request_can_be_reused(
    provider: httpx.Client, control: httpx.Client
) -> None:
    """A rejected request is not 'accepted', so its reference is not taken (see assumptions)."""
    offer = current_offer(provider, HOTEL)
    body = booking_body(offer)
    stale = {**body, "expectedOfferRevision": "q-stale"}

    rejected = post_booking(provider, stale, new_key())
    accepted = post_booking(provider, body, new_key())

    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["code"] == "OFFER_CHANGED"
    assert accepted.status_code == 201, accepted.text
    assert len(bookings_in_mock(control)) == 1


def test_references_are_scoped_per_caller(
    provider: httpx.Client, other_provider: httpx.Client, control: httpx.Client
) -> None:
    ref = new_ref()
    mine = post_booking(provider, booking_body(current_offer(provider, HOTEL), ref), new_key())
    theirs = post_booking(
        other_provider, booking_body(current_offer(other_provider, HOTEL), ref), new_key()
    )

    assert mine.status_code == 201, mine.text
    assert theirs.status_code == 201, theirs.text
    assert provider.get(f"/bookings/by-reference/{ref}").json()["id"] == mine.json()["id"]
    assert other_provider.get(f"/bookings/by-reference/{ref}").json()["id"] == theirs.json()["id"]
    assert len(bookings_in_mock(control)) == 2
