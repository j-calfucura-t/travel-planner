"""POST /bookings idempotency (openAPI.json createBooking description)."""

import json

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


def test_replay_same_key_same_body_returns_200_same_booking(
    provider: httpx.Client, control: httpx.Client
) -> None:
    body = booking_body(current_offer(provider, HOTEL))
    key = new_key()

    first = post_booking(provider, body, key)
    second = post_booking(provider, body, key)

    assert first.status_code == 201, first.text
    assert second.status_code == 200, second.text
    assert second.json() == first.json()
    assert len(bookings_in_mock(control)) == 1


def test_replay_after_quote_expired_and_price_changed_still_returns_200(
    provider: httpx.Client, control: httpx.Client
) -> None:
    body = booking_body(current_offer(provider, HOTEL))
    key = new_key()
    first = post_booking(provider, body, key)
    assert first.status_code == 201, first.text

    control.put(f"/offers/{HOTEL}", json={"price": "999.00"}).raise_for_status()
    control.post("/clock/advance", json={"seconds": 7200}).raise_for_status()
    replay = post_booking(provider, body, key)

    assert replay.status_code == 200, replay.text
    assert replay.json()["id"] == first.json()["id"]
    assert replay.json()["offer"]["price"]["amount"] == "420.00"


def test_replay_ignores_json_property_order(provider: httpx.Client, control: httpx.Client) -> None:
    body = booking_body(current_offer(provider, HOTEL))
    reordered = dict(reversed(list(body.items())))
    reordered["expectedPrice"] = dict(reversed(list(body["expectedPrice"].items())))
    assert json.dumps(reordered) != json.dumps(body)
    key = new_key()
    headers = {"Idempotency-Key": key, "Content-Type": "application/json"}

    first = provider.post("/bookings", content=json.dumps(body), headers=headers)
    second = provider.post("/bookings", content=json.dumps(reordered), headers=headers)

    assert first.status_code == 201, first.text
    assert second.status_code == 200, second.text
    assert second.json()["id"] == first.json()["id"]
    assert len(bookings_in_mock(control)) == 1


def test_same_key_different_body_returns_409_idempotency_conflict_and_creates_nothing(
    provider: httpx.Client, control: httpx.Client
) -> None:
    key = new_key()
    first = post_booking(provider, booking_body(current_offer(provider, HOTEL)), key)
    assert first.status_code == 201, first.text

    other_ref = new_ref()
    different = booking_body(current_offer(provider, ACTIVITY), other_ref)
    conflict = post_booking(provider, different, key)

    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["code"] == "IDEMPOTENCY_CONFLICT"
    assert provider.get(f"/bookings/by-reference/{other_ref}").status_code == 404
    assert len(bookings_in_mock(control)) == 1


def test_idempotency_keys_are_scoped_per_caller(
    provider: httpx.Client, other_provider: httpx.Client, control: httpx.Client
) -> None:
    key = new_key()
    mine = post_booking(provider, booking_body(current_offer(provider, HOTEL)), key)
    theirs = post_booking(other_provider, booking_body(current_offer(other_provider, HOTEL)), key)

    assert mine.status_code == 201, mine.text
    assert theirs.status_code == 201, theirs.text
    assert mine.json()["id"] != theirs.json()["id"]
    assert other_provider.get(f"/bookings/{mine.json()['id']}").status_code == 404
    assert len(bookings_in_mock(control)) == 2


def test_failed_booking_is_replayed_as_failed(
    provider: httpx.Client, control: httpx.Client
) -> None:
    control.put(
        f"/offers/{HOTEL}/outcome",
        json={"status": "failed", "failureCode": "SUPPLIER_DECLINED", "failureMessage": "No."},
    ).raise_for_status()
    body = booking_body(current_offer(provider, HOTEL))
    key = new_key()

    first = post_booking(provider, body, key)
    replay = post_booking(provider, body, key)

    assert first.status_code == 201, first.text
    assert first.json()["status"] == "failed"
    assert first.json()["failure"]["code"] == "SUPPLIER_DECLINED"
    assert replay.status_code == 200, replay.text
    assert replay.json()["id"] == first.json()["id"]
    assert replay.json()["status"] == "failed"
    assert len(bookings_in_mock(control)) == 1


def test_rejected_request_does_not_record_key(
    provider: httpx.Client, control: httpx.Client
) -> None:
    """Assumption: only accepted requests bind a key; a rejected request's key is re-evaluated."""
    offer = current_offer(provider, HOTEL)
    key = new_key()
    body = booking_body(offer)
    stale = {**body, "expectedPrice": {"amount": "1.00", "currency": "USD"}}

    rejected = post_booking(provider, stale, key)
    accepted = post_booking(provider, body, key)

    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["code"] == "OFFER_CHANGED"
    assert accepted.status_code == 201, accepted.text
    assert len(bookings_in_mock(control)) == 1


def test_replay_of_pending_booking_returns_its_current_state(
    provider: httpx.Client, control: httpx.Client
) -> None:
    control.put(
        f"/offers/{HOTEL}/outcome",
        json={"status": "pending", "pendingSeconds": 30, "resolvesTo": "confirmed"},
    ).raise_for_status()
    body = booking_body(current_offer(provider, HOTEL))
    key = new_key()
    first = post_booking(provider, body, key)
    assert first.json()["status"] == "pending"

    while_pending = post_booking(provider, body, key)
    control.post("/clock/advance", json={"seconds": 30}).raise_for_status()
    after = post_booking(provider, body, key)

    assert while_pending.status_code == 200
    assert while_pending.json()["status"] == "pending"
    assert after.status_code == 200
    assert after.json()["status"] == "confirmed"
    assert after.json()["id"] == first.json()["id"]
    assert after.json()["updatedAt"] > first.json()["updatedAt"]
