"""Provider client booking operations: every createBooking response becomes an explicit outcome.

Lost responses, timeouts and off-contract answers are Unknown (never proof of rejection);
429/503 are NotAccepted (the contract says no booking was created)."""

import json
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.config import Settings as AppSettings
from app.providers.client import ProviderClient, encode_booking_request
from app.providers.errors import ProviderNotFound
from app.providers.outcomes import (
    BookingAccepted,
    BookingNotAccepted,
    BookingRejected,
    BookingRequestError,
    BookingUnknown,
)
from tests.provider_mock.helpers import bookings_in_mock

pytestmark = pytest.mark.integration
HOTEL = "htl-lis-central-p2"


def make_client(
    settings: AppSettings, *, token: str | None = None, read_timeout: float = 1.0
) -> ProviderClient:
    return ProviderClient(
        base_url=settings.provider_base_url,
        token=settings.provider_token if token is None else token,
        connect_timeout=1.0,
        read_timeout=read_timeout,
    )


def new_key() -> str:
    return f"key-{uuid.uuid4()}"


def body_for(client: ProviderClient, offer_id: str = HOTEL, **override: Any) -> str:
    offer = client.get_offer(offer_id).offer
    fields: dict[str, Any] = {
        "client_reference": f"tp-{uuid.uuid4()}",
        "offer_id": offer.id,
        "expected_revision": offer.revision,
        "expected_price": offer.price.amount,
    }
    fields.update(override)
    return encode_booking_request(**fields)


@pytest.fixture
def client(app_settings: AppSettings, control: httpx.Client) -> ProviderClient:
    return make_client(app_settings)


def test_encode_booking_request_is_the_contract_body() -> None:
    text = encode_booking_request(
        client_reference="tp-1",
        offer_id=HOTEL,
        expected_revision="r1",
        expected_price=Decimal("420.00"),
    )
    assert json.loads(text) == {
        "clientReference": "tp-1",
        "offerId": HOTEL,
        "expectedOfferRevision": "r1",
        "expectedPrice": {"amount": "420.00", "currency": "USD"},
    }
    with pytest.raises(ValueError):
        encode_booking_request(
            client_reference="tp-1",
            offer_id=HOTEL,
            expected_revision="r1",
            expected_price=Decimal("420.5"),
        )


def test_create_returns_accepted_201_and_identical_replay_200(client: ProviderClient) -> None:
    key, body = new_key(), body_for(client)

    first = client.create_booking(key, body)
    replay = client.create_booking(key, body)

    assert isinstance(first, BookingAccepted) and isinstance(replay, BookingAccepted)
    assert (first.http_status, replay.http_status) == (201, 200)
    assert first.booking.status == "confirmed"
    assert first.booking.offer.price.amount == Decimal("420.00")
    assert replay.booking.id == first.booking.id
    assert first.raw["clientReference"] == json.loads(body)["clientReference"]


def test_offer_changed_and_unavailable_are_rejections(
    client: ProviderClient, control: httpx.Client
) -> None:
    changed = client.create_booking(new_key(), body_for(client, expected_price=Decimal("1.00")))
    control.put(f"/offers/{HOTEL}", json={"available": False}).raise_for_status()
    unavailable = client.create_booking(new_key(), body_for(client))

    assert isinstance(changed, BookingRejected) and changed.code == "OFFER_CHANGED"
    assert isinstance(unavailable, BookingRejected) and unavailable.code == "OFFER_UNAVAILABLE"
    assert changed.request_id


def test_unknown_offer_is_rejected_not_found(client: ProviderClient) -> None:
    body = encode_booking_request(
        client_reference=f"tp-{uuid.uuid4()}",
        offer_id="no-such-offer",
        expected_revision="r1",
        expected_price=Decimal("1.00"),
    )
    outcome = client.create_booking(new_key(), body)
    assert isinstance(outcome, BookingRejected) and outcome.code == "NOT_FOUND"


def test_key_and_reference_conflicts_are_rejections(client: ProviderClient) -> None:
    key, body = new_key(), body_for(client)
    assert isinstance(client.create_booking(key, body), BookingAccepted)

    key_conflict = client.create_booking(key, body_for(client))  # same key, other reference
    reference = json.loads(body)["clientReference"]
    ref_conflict = client.create_booking(new_key(), body_for(client, client_reference=reference))

    assert isinstance(key_conflict, BookingRejected) and key_conflict.code == "IDEMPOTENCY_CONFLICT"
    assert isinstance(ref_conflict, BookingRejected) and ref_conflict.code == "REFERENCE_CONFLICT"


@pytest.mark.parametrize(
    ("mode", "status", "retry_after"),
    [("rate_limit", 429, 2), ("unavailable", 503, None)],  # Retry-After is defined for 429 only
)
def test_429_and_503_are_not_accepted(
    client: ProviderClient, control: httpx.Client, mode: str, status: int, retry_after: int | None
) -> None:
    body = body_for(client)
    control.put("/operations/createBooking", json={"mode": mode, "retryAfter": 2, "count": 1})

    outcome = client.create_booking(new_key(), body)

    assert isinstance(outcome, BookingNotAccepted)
    assert outcome.http_status == status
    assert outcome.retry_after == retry_after
    assert bookings_in_mock(control) == []


def test_lost_response_is_unknown_and_the_booking_exists(
    client: ProviderClient, control: httpx.Client
) -> None:
    key, body = new_key(), body_for(client)
    control.put("/operations/createBooking", json={"mode": "commit_then_reset", "count": 1})

    outcome = client.create_booking(key, body)

    assert isinstance(outcome, BookingUnknown)
    assert len(bookings_in_mock(control)) == 1  # the provider did accept it


def test_hang_past_timeout_is_unknown(app_settings: AppSettings, control: httpx.Client) -> None:
    with make_client(app_settings, read_timeout=0.5) as impatient:
        body = body_for(impatient)
        control.put(
            "/operations/createBooking",
            json={"mode": "commit_then_hang", "delayMs": 2000, "count": 1},
        )
        outcome = impatient.create_booking(new_key(), body)
    assert isinstance(outcome, BookingUnknown)
    assert "timeout" in outcome.detail.lower()


def test_400_and_401_are_request_errors(app_settings: AppSettings, client: ProviderClient) -> None:
    body = body_for(client)
    too_long_key = client.create_booking("k" * 129, body)
    with make_client(app_settings, token="wrong") as unauthorized:
        wrong_token = unauthorized.create_booking(new_key(), body)

    assert isinstance(too_long_key, BookingRequestError) and too_long_key.http_status == 400
    assert isinstance(wrong_token, BookingRequestError) and wrong_token.http_status == 401


def test_lookup_by_reference_and_id(client: ProviderClient) -> None:
    body = body_for(client)
    created = client.create_booking(new_key(), body)
    assert isinstance(created, BookingAccepted)
    reference = json.loads(body)["clientReference"]

    by_reference = client.get_booking_by_reference(reference)
    by_id = client.get_booking(created.booking.id)

    assert by_reference.booking.id == by_id.booking.id == created.booking.id
    assert by_id.raw == created.raw
    with pytest.raises(ProviderNotFound):
        client.get_booking_by_reference(f"tp-{uuid.uuid4()}")


# --- Off-contract answers, against a scripted transport -----------------------------------

BODY = encode_booking_request(
    client_reference="tp-1",
    offer_id=HOTEL,
    expected_revision="r1",
    expected_price=Decimal("420.00"),
)
OFFER = {
    "id": HOTEL,
    "providerId": "supplier-a",
    "category": "accommodation",
    "title": "Hotel",
    "description": "Rooms.",
    "destination": "Lisbon",
    "startsAt": "2030-06-10T15:00:00+01:00",
    "endsAt": "2030-06-13T11:00:00+01:00",
    "travelers": 2,
    "price": {"amount": "420.00", "currency": "USD"},
    "revision": "r1",
    "available": True,
    "validUntil": "2030-01-01T00:00:00Z",
}
BOOKING = {
    "id": "b-1",
    "clientReference": "tp-1",
    "offer": OFFER,
    "status": "confirmed",
    "createdAt": "2029-01-01T00:00:00Z",
    "updatedAt": "2029-01-01T00:00:00Z",
}


def scripted(
    respond: Callable[[httpx.Request], httpx.Response],
) -> tuple[ProviderClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return respond(request)

    client = ProviderClient(
        base_url="http://provider.test/v1",
        token="t",
        connect_timeout=1,
        read_timeout=1,
        transport=httpx.MockTransport(handler),
    )
    return client, seen


def test_replay_sends_the_identical_body_and_key() -> None:
    client, seen = scripted(lambda r: httpx.Response(201, json=BOOKING))
    with client:
        client.create_booking("key-1", BODY)
        client.create_booking("key-1", BODY)
    assert [r.content for r in seen] == [BODY.encode(), BODY.encode()]
    assert [r.headers["Idempotency-Key"] for r in seen] == ["key-1", "key-1"]
    assert seen[0].headers["Content-Type"] == "application/json"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(
            500, json={"code": "PROVIDER_UNAVAILABLE", "message": "x", "requestId": "r"}
        ),
        httpx.Response(502, text="Bad gateway"),
        httpx.Response(201, text="not json"),
        httpx.Response(201, json={**BOOKING, "status": "unknown"}),
        httpx.Response(201, json={**BOOKING, "clientReference": "someone-else"}),
        httpx.Response(201, json={**BOOKING, "status": "failed"}),  # failed without failure
        httpx.Response(404, text="proxy says no"),
        httpx.Response(409, json={"code": "SOMETHING_NEW", "message": "x", "requestId": "r"}),
    ],
    ids=[
        "500",
        "502",
        "not-json",
        "bad-status",
        "other-reference",
        "failed-no-failure",
        "404-proxy",
        "409-unlisted",
    ],
)
def test_off_contract_answers_are_unknown(response: httpx.Response) -> None:
    client, _ = scripted(lambda r: response)
    with client:
        outcome = client.create_booking("key-1", BODY)
    assert isinstance(outcome, BookingUnknown)
