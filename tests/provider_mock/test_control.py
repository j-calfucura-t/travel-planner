"""Controllable clock and deliberate fixture reset."""

import httpx
import pytest

from tests.provider_mock.helpers import (
    HOTEL,
    booking_body,
    bookings_in_mock,
    current_offer,
    new_key,
    post_booking,
)

pytestmark = pytest.mark.integration


def test_clock_can_be_frozen_and_advanced(control: httpx.Client) -> None:
    frozen = control.put("/clock", json={"now": "2030-06-01T12:00:00Z", "frozen": True})
    assert frozen.json()["now"] == "2030-06-01T12:00:00Z"
    assert control.get("/clock").json()["now"] == "2030-06-01T12:00:00Z"

    advanced = control.post("/clock/advance", json={"seconds": 90})

    assert advanced.json()["now"] == "2030-06-01T12:01:30Z"


def test_reset_clears_bookings_and_idempotency_keys(
    provider: httpx.Client, control: httpx.Client
) -> None:
    body = booking_body(current_offer(provider, HOTEL))
    key = new_key()
    assert post_booking(provider, body, key).status_code == 201

    control.post("/reset").raise_for_status()

    assert bookings_in_mock(control) == []
    assert post_booking(provider, body, key).status_code == 201
