"""Whole-operation faults: 503 / 429 / delay. 503 and 429 never create a booking."""

import time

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


def _fault(control: httpx.Client, operation: str, **fault: object) -> None:
    control.put(f"/operations/{operation}", json=fault).raise_for_status()


def test_503_on_create_booking_creates_no_booking_and_same_key_can_retry(
    provider: httpx.Client, control: httpx.Client
) -> None:
    body = booking_body(current_offer(provider, HOTEL))
    key = new_key()
    _fault(control, "createBooking", mode="unavailable", count=1)

    failed = post_booking(provider, body, key)
    assert failed.status_code == 503
    assert failed.json()["code"] == "PROVIDER_UNAVAILABLE"
    assert bookings_in_mock(control) == []

    retried = post_booking(provider, body, key)
    assert retried.status_code == 201, retried.text


def test_429_on_create_booking_creates_no_booking_and_sets_retry_after(
    provider: httpx.Client, control: httpx.Client
) -> None:
    body = booking_body(current_offer(provider, HOTEL))
    _fault(control, "createBooking", mode="rate_limit", retryAfter=2, count=1)

    response = post_booking(provider, body, new_key())

    assert response.status_code == 429
    assert response.json()["code"] == "RATE_LIMITED"
    assert response.headers["Retry-After"] == "2"
    assert bookings_in_mock(control) == []


@pytest.mark.parametrize(
    ("operation", "path"),
    [("getOffer", f"/offers/{HOTEL}"), ("getBooking", "/bookings/bk-x")],
)
def test_503_fault_on_read_operations(
    provider: httpx.Client, control: httpx.Client, operation: str, path: str
) -> None:
    _fault(control, operation, mode="unavailable")
    response = provider.get(path)
    assert response.status_code == 503
    assert response.json()["code"] == "PROVIDER_UNAVAILABLE"


def test_delay_fault_slows_the_response(provider: httpx.Client, control: httpx.Client) -> None:
    _fault(control, "getOffer", mode="delay", delayMs=300, count=1)

    started = time.monotonic()
    assert provider.get(f"/offers/{HOTEL}").status_code == 200
    assert time.monotonic() - started >= 0.3


def test_auth_is_checked_before_faults(mock_url: str, control: httpx.Client) -> None:
    _fault(control, "getOffer", mode="unavailable")
    response = httpx.get(f"{mock_url}/v1/offers/{HOTEL}")
    assert response.status_code == 401


def test_clearing_faults_restores_normal_behavior(
    provider: httpx.Client, control: httpx.Client
) -> None:
    _fault(control, "getOffer", mode="unavailable")
    control.delete("/faults").raise_for_status()
    assert provider.get(f"/offers/{HOTEL}").status_code == 200


@pytest.mark.parametrize(
    ("operation", "method", "path"),
    [
        ("getOffer", "GET", f"/offers/{HOTEL}"),
        ("getBooking", "GET", "/bookings/bk-x"),
        ("getBookingByReference", "GET", "/bookings/by-reference/ref-x"),
        ("searchOffers", "POST", "/offers/search"),
    ],
)
def test_429_fault_on_other_operations_sets_retry_after(
    provider: httpx.Client, control: httpx.Client, operation: str, method: str, path: str
) -> None:
    _fault(control, operation, mode="rate_limit", retryAfter=4)
    search = {
        "category": "activity",
        "destination": "Lisbon",
        "startsOn": "2030-06-11",
        "endsOn": "2030-06-11",
        "travelers": 2,
    }

    response = provider.request(method, path, json=search if method == "POST" else None)

    assert response.status_code == 429
    assert response.json()["code"] == "RATE_LIMITED"
    assert response.headers["Retry-After"] == "4"
