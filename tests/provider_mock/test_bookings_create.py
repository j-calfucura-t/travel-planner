"""POST /bookings: atomic check of revision, price, validity and availability."""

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
T0 = "2030-05-01T12:00:00Z"


def test_new_booking_returns_201_with_accepted_offer_snapshot(provider: httpx.Client) -> None:
    offer = current_offer(provider, HOTEL)
    body = booking_body(offer)

    response = post_booking(provider, body, new_key())

    assert response.status_code == 201, response.text
    booking = response.json()
    assert booking["status"] == "confirmed"
    assert booking["clientReference"] == body["clientReference"]
    assert booking["offer"] == offer
    assert "failure" not in booking


def test_revision_mismatch_returns_409_offer_changed(provider: httpx.Client) -> None:
    body = {**booking_body(current_offer(provider, HOTEL)), "expectedOfferRevision": "q-old"}

    response = post_booking(provider, body, new_key())

    assert response.status_code == 409
    assert response.json()["code"] == "OFFER_CHANGED"


def test_price_mismatch_returns_409_offer_changed(provider: httpx.Client) -> None:
    body = booking_body(current_offer(provider, HOTEL))
    body["expectedPrice"] = {"amount": "419.99", "currency": "USD"}

    response = post_booking(provider, body, new_key())

    assert response.status_code == 409
    assert response.json()["code"] == "OFFER_CHANGED"


def _quote_valid_for_60s_from_t0(provider: httpx.Client, control: httpx.Client) -> dict[str, str]:
    control.put("/clock", json={"now": T0, "frozen": True}).raise_for_status()
    control.put(f"/offers/{HOTEL}", json={"validForSeconds": 60}).raise_for_status()
    offer = current_offer(provider, HOTEL)
    assert offer["validUntil"] == "2030-05-01T12:01:00Z"
    return booking_body(offer)


def test_acceptance_at_exactly_valid_until_is_rejected(
    provider: httpx.Client, control: httpx.Client
) -> None:
    body = _quote_valid_for_60s_from_t0(provider, control)
    control.put("/clock", json={"now": "2030-05-01T12:01:00Z", "frozen": True}).raise_for_status()

    response = post_booking(provider, body, new_key())

    assert response.status_code == 409, response.text
    assert response.json()["code"] == "OFFER_CHANGED"


def test_acceptance_one_second_before_valid_until_is_accepted(
    provider: httpx.Client, control: httpx.Client
) -> None:
    body = _quote_valid_for_60s_from_t0(provider, control)
    control.put("/clock", json={"now": "2030-05-01T12:00:59Z", "frozen": True}).raise_for_status()

    response = post_booking(provider, body, new_key())

    assert response.status_code == 201, response.text


def test_unavailable_offer_returns_409_offer_unavailable(
    provider: httpx.Client, control: httpx.Client
) -> None:
    control.put(f"/offers/{HOTEL}", json={"available": False}).raise_for_status()
    body = booking_body(current_offer(provider, HOTEL))

    response = post_booking(provider, body, new_key())

    assert response.status_code == 409
    assert response.json()["code"] == "OFFER_UNAVAILABLE"


def test_unknown_offer_returns_404(provider: httpx.Client) -> None:
    body = booking_body(current_offer(provider, HOTEL))
    body["offerId"] = "no-such-offer"

    response = post_booking(provider, body, new_key())

    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


def test_rejection_creates_no_booking(provider: httpx.Client, control: httpx.Client) -> None:
    body = {**booking_body(current_offer(provider, HOTEL)), "expectedOfferRevision": "q-old"}

    assert post_booking(provider, body, new_key()).status_code == 409

    assert provider.get(f"/bookings/by-reference/{body['clientReference']}").status_code == 404
    assert bookings_in_mock(control) == []
