"""Simultaneous booking requests: exactly one booking per intent / reference / last unit."""

from collections import Counter

import httpx
import pytest

from tests.provider_mock.conftest import ClientFactory
from tests.provider_mock.helpers import (
    LAST_ROOM,
    booking_body,
    bookings_in_mock,
    current_offer,
    new_key,
    new_ref,
    post_booking,
    run_concurrently,
)

pytestmark = pytest.mark.integration
N = 20


def test_concurrent_identical_requests_create_exactly_one_booking(
    provider: httpx.Client, make_client: ClientFactory, control: httpx.Client
) -> None:
    body = booking_body(current_offer(provider, "htl-lis-central-p2"))
    key = new_key()
    clients = [make_client() for _ in range(N)]

    responses = run_concurrently(N, lambda i: post_booking(clients[i], body, key))

    statuses = Counter(r.status_code for r in responses)
    assert statuses == {201: 1, 200: N - 1}, [r.text for r in responses if r.status_code >= 300]
    assert len({r.json()["id"] for r in responses}) == 1
    assert len(bookings_in_mock(control)) == 1


def test_concurrent_different_keys_same_reference_create_one_booking(
    provider: httpx.Client, make_client: ClientFactory, control: httpx.Client
) -> None:
    body = booking_body(current_offer(provider, "htl-lis-central-p2"), new_ref())
    clients = [make_client() for _ in range(N)]

    responses = run_concurrently(N, lambda i: post_booking(clients[i], body, new_key()))

    statuses = Counter(r.status_code for r in responses)
    assert statuses == {201: 1, 409: N - 1}, [r.text for r in responses if r.status_code >= 500]
    assert {r.json()["code"] for r in responses if r.status_code == 409} == {"REFERENCE_CONFLICT"}
    assert len(bookings_in_mock(control)) == 1


def test_concurrent_last_unit_one_booked_one_unavailable(
    provider: httpx.Client, make_client: ClientFactory, control: httpx.Client
) -> None:
    offer = current_offer(provider, LAST_ROOM)
    clients = [make_client() for _ in range(N)]

    responses = run_concurrently(
        N, lambda i: post_booking(clients[i], booking_body(offer), new_key())
    )

    statuses = Counter(r.status_code for r in responses)
    assert statuses == {201: 1, 409: N - 1}, [r.text for r in responses if r.status_code >= 500]
    assert {r.json()["code"] for r in responses if r.status_code == 409} == {"OFFER_UNAVAILABLE"}
    assert len(bookings_in_mock(control)) == 1
    assert current_offer(provider, LAST_ROOM)["available"] is False


def test_concurrent_identical_requests_on_last_unit_all_get_the_same_booking(
    provider: httpx.Client, make_client: ClientFactory, control: httpx.Client
) -> None:
    """Losers of the race must replay the winner, not re-check terms the winner just changed."""
    body = booking_body(current_offer(provider, LAST_ROOM))
    key = new_key()
    clients = [make_client() for _ in range(N)]

    responses = run_concurrently(N, lambda i: post_booking(clients[i], body, key))

    statuses = Counter(r.status_code for r in responses)
    assert statuses == {201: 1, 200: N - 1}, Counter(r.text[:60] for r in responses)
    assert len({r.json()["id"] for r in responses}) == 1
    assert len(bookings_in_mock(control)) == 1


def test_concurrent_same_reference_on_last_unit_get_reference_conflict(
    provider: httpx.Client, make_client: ClientFactory, control: httpx.Client
) -> None:
    """A new key with an accepted reference is REFERENCE_CONFLICT, even if the offer sold out."""
    body = booking_body(current_offer(provider, LAST_ROOM), new_ref())
    clients = [make_client() for _ in range(N)]

    responses = run_concurrently(N, lambda i: post_booking(clients[i], body, new_key()))

    statuses = Counter(r.status_code for r in responses)
    assert statuses == {201: 1, 409: N - 1}, [r.text for r in responses if r.status_code >= 500]
    assert {r.json()["code"] for r in responses if r.status_code == 409} == {"REFERENCE_CONFLICT"}
    assert len(bookings_in_mock(control)) == 1
