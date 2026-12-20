"""The app's provider client: strict parsing and explicit failure kinds (real mock over HTTP)."""

import json
import logging
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.config import Settings as AppSettings
from app.providers.client import ProviderClient
from app.providers.errors import ProviderNotFound, ProviderUnavailable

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


def test_get_offer_parses_the_contract_offer(
    app_settings: AppSettings, control: httpx.Client
) -> None:
    with make_client(app_settings) as client:
        result = client.get_offer(HOTEL)

    assert result.offer.id == HOTEL
    assert result.offer.price.amount == Decimal("420.00")
    assert result.offer.starts_at.utcoffset() == timedelta(hours=1)
    assert result.raw["price"] == {"amount": "420.00", "currency": "USD"}  # exactly as received


def test_unknown_offer_raises_not_found(app_settings: AppSettings, control: httpx.Client) -> None:
    with make_client(app_settings) as client, pytest.raises(ProviderNotFound):
        client.get_offer("no-such-offer")


def test_503_raises_unavailable(app_settings: AppSettings, control: httpx.Client) -> None:
    control.put("/operations/getOffer", json={"mode": "unavailable"}).raise_for_status()
    with make_client(app_settings) as client, pytest.raises(ProviderUnavailable) as caught:
        client.get_offer(HOTEL)
    assert caught.value.reason == "unavailable"


def test_429_raises_rate_limited_with_retry_after(
    app_settings: AppSettings, control: httpx.Client
) -> None:
    control.put("/operations/getOffer", json={"mode": "rate_limit", "retryAfter": 3})
    with make_client(app_settings) as client, pytest.raises(ProviderUnavailable) as caught:
        client.get_offer(HOTEL)
    assert (caught.value.reason, caught.value.retry_after) == ("rate_limited", 3)


def test_slow_provider_raises_timeout(app_settings: AppSettings, control: httpx.Client) -> None:
    control.put("/operations/getOffer", json={"mode": "delay", "delayMs": 1500, "count": 1})
    with (
        make_client(app_settings, read_timeout=0.3) as client,
        pytest.raises(ProviderUnavailable) as caught,
    ):
        client.get_offer(HOTEL)
    assert caught.value.reason == "timeout"


def test_wrong_token_raises_unavailable_auth(
    app_settings: AppSettings, control: httpx.Client
) -> None:
    with (
        make_client(app_settings, token="wrong") as client,
        pytest.raises(ProviderUnavailable) as caught,
    ):
        client.get_offer(HOTEL)
    assert caught.value.reason == "auth"


def test_contract_drift_raises_malformed() -> None:
    """A response that violates the contract is a provider failure, not a usable offer."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"id": HOTEL, "price": {"amount": "420", "currency": "USD"}}
        )

    client = ProviderClient(
        base_url="http://provider.test/v1",
        token="t",
        connect_timeout=1,
        read_timeout=1,
        transport=httpx.MockTransport(handler),
    )
    with client, pytest.raises(ProviderUnavailable) as caught:
        client.get_offer(HOTEL)
    assert caught.value.reason == "malformed"


# --- Contract edge cases against a scripted transport -------------------------------------

VALID_OFFER: dict[str, Any] = {
    "id": HOTEL,
    "providerId": "supplier-a",
    "category": "accommodation",
    "title": "Hotel",
    "description": "Rooms for two.",
    "destination": "Lisbon",
    "startsAt": "2030-06-10T15:00:00+01:00",
    "endsAt": "2030-06-13T11:00:00+01:00",
    "travelers": 2,
    "price": {"amount": "420.00", "currency": "USD"},
    "revision": "r1",
    "available": True,
    "validUntil": "2030-01-01T00:00:00Z",
}
ERROR_404 = {"code": "NOT_FOUND", "message": "No such offer.", "requestId": "req-404"}


def scripted(
    respond: Callable[[httpx.Request], httpx.Response],
) -> tuple[ProviderClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return respond(request)

    client = ProviderClient(
        base_url="http://provider.test/v1",
        token="secret-token",
        connect_timeout=1,
        read_timeout=1,
        transport=httpx.MockTransport(handler),
    )
    return client, seen


@pytest.mark.parametrize("offer_id", [".", ".."])
def test_dot_segment_ids_are_not_found_without_a_request(offer_id: str) -> None:
    """httpx would collapse '.'/'..' and call another URL; they can never name an offer."""
    client, seen = scripted(lambda r: httpx.Response(200, json=VALID_OFFER))
    with client, pytest.raises(ProviderNotFound):
        client.get_offer(offer_id)
    assert seen == []


def test_offer_id_is_sent_as_one_encoded_segment_with_bearer_token() -> None:
    client, seen = scripted(lambda r: httpx.Response(404, json=ERROR_404))
    with client, pytest.raises(ProviderNotFound):
        client.get_offer("a/b ?%")
    assert seen[0].url.raw_path == b"/v1/offers/a%2Fb%20%3F%25"
    assert seen[0].headers["Authorization"] == "Bearer secret-token"


@pytest.mark.parametrize(
    "body",
    [b"<html>Not Found</html>", json.dumps({"detail": "Not Found"}).encode()],
    ids=["html", "non-contract-json"],
)
def test_404_without_contract_error_is_unavailable_not_missing(body: bytes) -> None:
    """A wrong base URL or a proxy 404 must not make every offer look nonexistent."""
    client, _ = scripted(lambda r: httpx.Response(404, content=body))
    with client, pytest.raises(ProviderUnavailable) as caught:
        client.get_offer(HOTEL)
    assert caught.value.reason == "unavailable"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("startsAt", "2030-06-10 15:00:00+01:00"),  # space separator: not RFC 3339
        ("startsAt", 1907067600),  # a number is not a date-time string
        ("startsAt", "2030-06-10T15:00:00"),  # no offset
        ("validUntil", "2030-01-01"),  # a date, not a date-time
        ("endsAt", "2030-06-10T15:00:00+01:00"),  # not later than startsAt
        ("travelers", 2.0),
        ("available", "true"),
        ("unexpected", "x"),  # additionalProperties: false
    ],
)
def test_contract_violations_are_malformed(field: str, value: object) -> None:
    client, _ = scripted(lambda r: httpx.Response(200, json={**VALID_OFFER, field: value}))
    with client, pytest.raises(ProviderUnavailable) as caught:
        client.get_offer(HOTEL)
    assert caught.value.reason == "malformed"


def test_rfc3339_variants_are_accepted() -> None:
    offer = {
        **VALID_OFFER,
        "startsAt": "2030-06-10T15:00:00.5+01:00",
        "validUntil": "2030-01-01T00:00:00z",
    }
    client, _ = scripted(lambda r: httpx.Response(200, json=offer))
    with client:
        result = client.get_offer(HOTEL)
    assert result.offer.starts_at.utcoffset() == timedelta(hours=1)
    assert result.offer.valid_until.utcoffset() == timedelta(0)


def test_retry_after_is_capped() -> None:
    client, _ = scripted(
        lambda r: httpx.Response(429, json=ERROR_404, headers={"Retry-After": "86400"})
    )
    with client, pytest.raises(ProviderUnavailable) as caught:
        client.get_offer(HOTEL)
    assert caught.value.retry_after == 60


def test_failures_log_status_code_and_provider_request_id(caplog: pytest.LogCaptureFixture) -> None:
    body = {"code": "PROVIDER_UNAVAILABLE", "message": "Down.", "requestId": "req-abc123"}
    client, _ = scripted(lambda r: httpx.Response(503, json=body))
    with (
        caplog.at_level(logging.WARNING, logger="app.providers"),
        client,
        pytest.raises(ProviderUnavailable) as caught,
    ):
        client.get_offer(HOTEL)
    assert caught.value.request_id == "req-abc123"
    assert "503" in caplog.text
    assert "PROVIDER_UNAVAILABLE" in caplog.text
    assert "req-abc123" in caplog.text


def test_amount_too_large_to_store_is_malformed() -> None:
    """The contract allows any size; NUMERIC(12,2) does not. Refuse it here, not with a 500."""
    offer = {**VALID_OFFER, "price": {"amount": "10000000000.00", "currency": "USD"}}
    client, _ = scripted(lambda r: httpx.Response(200, json=offer))
    with client, pytest.raises(ProviderUnavailable) as caught:
        client.get_offer(HOTEL)
    assert caught.value.reason == "malformed"


def test_largest_storable_amount_is_accepted() -> None:
    offer = {**VALID_OFFER, "price": {"amount": "9999999999.99", "currency": "USD"}}
    client, _ = scripted(lambda r: httpx.Response(200, json=offer))
    with client:
        assert client.get_offer(HOTEL).offer.price.amount == Decimal("9999999999.99")
