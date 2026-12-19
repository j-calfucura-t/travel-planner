"""Accepted bookings: pending -> confirmed|failed, terminal states, immutable snapshots."""

from datetime import datetime, timedelta

import httpx
import pytest

from tests.provider_mock.helpers import HOTEL, booking_body, current_offer, new_key, post_booking

pytestmark = pytest.mark.integration


def _book(provider: httpx.Client) -> dict[str, object]:
    response = post_booking(provider, booking_body(current_offer(provider, HOTEL)), new_key())
    assert response.status_code == 201, response.text
    booking: dict[str, object] = response.json()
    return booking


def _ts(value: object) -> datetime:
    return datetime.fromisoformat(str(value))


def test_pending_booking_confirms_at_scheduled_time(
    provider: httpx.Client, control: httpx.Client
) -> None:
    control.put(
        f"/offers/{HOTEL}/outcome",
        json={"status": "pending", "pendingSeconds": 60, "resolvesTo": "confirmed"},
    ).raise_for_status()
    booking = _book(provider)
    assert booking["status"] == "pending"
    assert provider.get(f"/bookings/{booking['id']}").json()["status"] == "pending"

    control.post("/clock/advance", json={"seconds": 61}).raise_for_status()
    later = provider.get(f"/bookings/{booking['id']}").json()

    assert later["status"] == "confirmed"
    assert "failure" not in later
    assert later["createdAt"] == booking["createdAt"]
    assert _ts(later["updatedAt"]) - _ts(later["createdAt"]) == timedelta(seconds=60)


def test_pending_booking_can_fail_with_failure_details(
    provider: httpx.Client, control: httpx.Client
) -> None:
    control.put(
        f"/offers/{HOTEL}/outcome",
        json={
            "status": "pending",
            "pendingSeconds": 5,
            "resolvesTo": "failed",
            "failureCode": "SUPPLIER_DECLINED",
            "failureMessage": "Sold out at the supplier.",
        },
    ).raise_for_status()
    booking = _book(provider)
    assert "failure" not in booking

    control.post("/clock/advance", json={"seconds": 5}).raise_for_status()
    later = provider.get(f"/bookings/by-reference/{booking['clientReference']}").json()

    assert later["status"] == "failed"
    assert later["failure"] == {"code": "SUPPLIER_DECLINED", "message": "Sold out at the supplier."}


def test_terminal_outcome_never_reverses(provider: httpx.Client, control: httpx.Client) -> None:
    booking = _book(provider)
    control.put(f"/offers/{HOTEL}/outcome", json={"status": "failed"}).raise_for_status()
    control.post("/clock/advance", json={"seconds": 3600}).raise_for_status()

    assert provider.get(f"/bookings/{booking['id']}").json()["status"] == "confirmed"


def test_booking_snapshot_unchanged_when_offer_changes(
    provider: httpx.Client, control: httpx.Client
) -> None:
    booking = _book(provider)
    control.put(f"/offers/{HOTEL}", json={"price": "999.00"}).raise_for_status()

    later = provider.get(f"/bookings/{booking['id']}").json()

    assert later["offer"] == booking["offer"]
    assert current_offer(provider, HOTEL)["price"]["amount"] == "999.00"


def test_bookings_are_invisible_to_other_callers(
    provider: httpx.Client, other_provider: httpx.Client
) -> None:
    booking = _book(provider)

    assert other_provider.get(f"/bookings/{booking['id']}").status_code == 404
    by_ref = other_provider.get(f"/bookings/by-reference/{booking['clientReference']}")
    assert by_ref.status_code == 404
    assert by_ref.json()["code"] == "NOT_FOUND"
