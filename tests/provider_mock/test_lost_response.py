"""Booking committed but the response never arrives: the outcome stays recoverable."""

import httpx
import pytest

from tests.provider_mock.conftest import ClientFactory
from tests.provider_mock.helpers import (
    HOTEL,
    booking_body,
    bookings_in_mock,
    current_offer,
    new_key,
    post_booking,
)

pytestmark = pytest.mark.integration


def test_commit_then_reset_booking_is_visible_by_reference_and_replayable(
    provider: httpx.Client, control: httpx.Client
) -> None:
    body = booking_body(current_offer(provider, HOTEL))
    key = new_key()
    control.put("/operations/createBooking", json={"mode": "commit_then_reset", "count": 1})

    with pytest.raises((httpx.RemoteProtocolError, httpx.ReadError)):
        post_booking(provider, body, key)

    found = provider.get(f"/bookings/by-reference/{body['clientReference']}")
    assert found.status_code == 200
    replay = post_booking(provider, body, key)
    assert replay.status_code == 200
    assert replay.json()["id"] == found.json()["id"]
    assert len(bookings_in_mock(control)) == 1


def test_commit_then_hang_booking_exists_before_response(
    make_client: ClientFactory, control: httpx.Client
) -> None:
    impatient = make_client(timeout=0.5)
    body = booking_body(current_offer(impatient, HOTEL))
    key = new_key()
    control.put(
        "/operations/createBooking",
        json={"mode": "commit_then_hang", "delayMs": 2000, "count": 1},
    )

    with pytest.raises(httpx.ReadTimeout):
        post_booking(impatient, body, key)

    found = impatient.get(f"/bookings/by-reference/{body['clientReference']}")
    assert found.status_code == 200
    replay = post_booking(impatient, body, key)
    assert replay.status_code == 200
    assert replay.json()["id"] == found.json()["id"]
