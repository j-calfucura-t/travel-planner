"""The app's provider client: strict parsing and explicit failure kinds (real mock over HTTP)."""

from datetime import timedelta
from decimal import Decimal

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
