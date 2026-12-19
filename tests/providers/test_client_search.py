"""Provider client search: complete, partial, empty and failed results are told apart."""

import json
from collections.abc import Callable
from datetime import date
from typing import Any

import httpx
import pytest

from app.config import Settings as AppSettings
from app.providers.client import ProviderClient
from app.providers.errors import ProviderUnavailable

pytestmark = pytest.mark.integration

LISBON_STAY: dict[str, Any] = {
    "category": "accommodation",
    "destination": "Lisbon",
    "starts_on": date(2030, 6, 10),
    "ends_on": date(2030, 6, 13),
    "travelers": 2,
}


def make_client(settings: AppSettings, *, read_timeout: float = 1.0) -> ProviderClient:
    return ProviderClient(
        base_url=settings.provider_base_url,
        token=settings.provider_token,
        connect_timeout=1.0,
        read_timeout=read_timeout,
    )


@pytest.fixture
def client(app_settings: AppSettings, control: httpx.Client) -> ProviderClient:
    return make_client(app_settings)


def test_search_returns_complete_results(client: ProviderClient) -> None:
    result = client.search_offers(**LISBON_STAY)

    assert result.partial is False and result.warnings == []
    assert {o.id for o in result.offers} == {
        "htl-lis-central-p2",
        "htl-lis-budget-p2",
        "htl-lis-lastroom-p2",
    }
    assert result.searched_at.tzinfo is not None


def test_transport_search_sends_origin(client: ProviderClient) -> None:
    result = client.search_offers(
        category="transport",
        destination="Porto",
        origin="Lisbon",
        starts_on=date(2030, 6, 13),
        ends_on=date(2030, 6, 16),
        travelers=2,
    )
    assert [o.id for o in result.offers] == ["trn-lis-opo-p2"]


def test_partial_search_keeps_successful_suppliers_with_warnings(
    client: ProviderClient, control: httpx.Client
) -> None:
    control.put("/suppliers/supplier-c", json={"mode": "fail"}).raise_for_status()

    result = client.search_offers(**LISBON_STAY)

    assert result.partial is True
    assert [(w.provider_id, w.code) for w in result.warnings] == [
        ("supplier-c", "PROVIDER_UNAVAILABLE")
    ]
    assert result.offers  # supplier-a's hotels are still useful
    assert {o.provider_id for o in result.offers} == {"supplier-a"}


def test_empty_search_is_complete(client: ProviderClient) -> None:
    result = client.search_offers(**{**LISBON_STAY, "destination": "Atlantis"})
    assert (result.offers, result.partial, result.warnings) == ([], False, [])


def test_all_suppliers_failing_raises_unavailable(
    client: ProviderClient, control: httpx.Client
) -> None:
    for supplier in ["supplier-a", "supplier-c"]:
        control.put(f"/suppliers/{supplier}", json={"mode": "fail"}).raise_for_status()
    with pytest.raises(ProviderUnavailable) as caught:
        client.search_offers(**LISBON_STAY)
    assert caught.value.reason == "unavailable"


def test_rate_limited_search_raises_with_retry_after(
    client: ProviderClient, control: httpx.Client
) -> None:
    control.put(
        "/operations/searchOffers", json={"mode": "rate_limit", "retryAfter": 4, "count": 1}
    ).raise_for_status()
    with pytest.raises(ProviderUnavailable) as caught:
        client.search_offers(**LISBON_STAY)
    assert (caught.value.reason, caught.value.retry_after) == ("rate_limited", 4)


def test_search_timeout_raises_unavailable(
    app_settings: AppSettings, control: httpx.Client
) -> None:
    control.put(
        "/operations/searchOffers", json={"mode": "delay", "delayMs": 1500, "count": 1}
    ).raise_for_status()
    with (
        make_client(app_settings, read_timeout=0.3) as impatient,
        pytest.raises(ProviderUnavailable) as caught,
    ):
        impatient.search_offers(**LISBON_STAY)
    assert caught.value.reason == "timeout"


# --- Request shape and response consistency, against a scripted transport ------------------

COMPLETE = {"offers": [], "partial": False, "warnings": [], "searchedAt": "2030-06-01T12:00:00Z"}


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


def test_search_request_omits_absent_fields() -> None:
    client, seen = scripted(lambda r: httpx.Response(200, json=COMPLETE))
    with client:
        client.search_offers(**LISBON_STAY)
    assert seen[0].url.path == "/v1/offers/search"
    assert json.loads(seen[0].content) == {
        "category": "accommodation",
        "destination": "Lisbon",
        "startsOn": "2030-06-10",
        "endsOn": "2030-06-13",
        "travelers": 2,
    }


@pytest.mark.parametrize(
    "body",
    [
        {**COMPLETE, "partial": True},  # partial without a warning
        {
            **COMPLETE,
            "warnings": [{"providerId": "s", "code": "PROVIDER_TIMEOUT", "message": "slow"}],
        },  # complete with a warning
        {
            **COMPLETE,
            "partial": True,
            "warnings": [{"providerId": "s", "code": "SOMETHING_ELSE", "message": "x"}],
        },
        {**COMPLETE, "searchedAt": "2030-06-01 12:00:00Z"},
        {"offers": [], "partial": False, "warnings": []},
    ],
    ids=["partial-no-warning", "complete-with-warning", "unknown-code", "bad-time", "missing"],
)
def test_inconsistent_or_off_contract_results_are_malformed(body: dict[str, Any]) -> None:
    client, _ = scripted(lambda r: httpx.Response(200, json=body))
    with client, pytest.raises(ProviderUnavailable) as caught:
        client.search_offers(**LISBON_STAY)
    assert caught.value.reason == "malformed"


def test_400_is_a_request_problem_not_a_provider_outage() -> None:
    error = {"code": "BAD_REQUEST", "message": "Unknown supplier.", "requestId": "r"}
    client, _ = scripted(lambda r: httpx.Response(400, json=error))
    with client, pytest.raises(ProviderUnavailable) as caught:
        client.search_offers(**LISBON_STAY)
    assert caught.value.reason == "bad_request"
