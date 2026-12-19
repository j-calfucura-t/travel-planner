"""POST /offers/search: matching rules, complete / partial / empty / failed results."""

import time
from datetime import datetime
from typing import Any

import httpx
import pytest

pytestmark = pytest.mark.integration

LISBON_STAY = {
    "category": "accommodation",
    "destination": "Lisbon",
    "startsOn": "2030-06-10",
    "endsOn": "2030-06-13",
    "travelers": 2,
}
LISBON_HOTELS = {"htl-lis-central-p2", "htl-lis-budget-p2", "htl-lis-lastroom-p2"}


def _search(client: httpx.Client, **overrides: Any) -> httpx.Response:
    return client.post("/offers/search", json={**LISBON_STAY, **overrides})


def _ids(response: httpx.Response) -> set[str]:
    return {o["id"] for o in response.json()["offers"]}


def _supplier(control: httpx.Client, provider_id: str, **fault: Any) -> None:
    control.put(f"/suppliers/{provider_id}", json=fault).raise_for_status()


# --- matching ------------------------------------------------------------------------------


def test_complete_search_returns_offers_fitting_party_and_window(
    provider: httpx.Client, control: httpx.Client
) -> None:
    control.put("/clock", json={"now": "2030-06-01T12:00:00Z", "frozen": True})

    response = _search(provider)

    assert response.status_code == 200, response.text
    body = response.json()
    assert _ids(response) == LISBON_HOTELS
    assert body["partial"] is False
    assert body["warnings"] == []
    assert body["searchedAt"] == "2030-06-01T12:00:00Z"
    assert all(o["travelers"] == 2 for o in body["offers"])


def test_destination_match_is_case_insensitive(provider: httpx.Client) -> None:
    assert _ids(_search(provider, destination="  lIsBoN ")) == LISBON_HOTELS


def test_window_must_contain_the_whole_offer_in_local_dates(provider: httpx.Client) -> None:
    """Checkout on 2030-06-13 does not fit a window ending 2030-06-12."""
    response = _search(provider, endsOn="2030-06-12")
    assert response.status_code == 200
    assert response.json() == {**response.json(), "offers": [], "partial": False, "warnings": []}


def test_party_larger_than_offer_capacity_is_excluded(provider: httpx.Client) -> None:
    assert _ids(_search(provider, travelers=5)) == {"htl-lis-central-p5", "htl-lis-budget-p5"}


def test_transport_search_matches_origin(provider: httpx.Client) -> None:
    flights = {"category": "transport", "startsOn": "2030-06-10", "endsOn": "2030-06-10"}
    from_london = _search(provider, **flights, origin="london")
    from_porto = _search(provider, **flights, origin="Porto")

    assert _ids(from_london) == {"flt-lon-lis-am-p2", "flt-lon-lis-pm-p2"}
    assert all(o["origin"] == "London" for o in from_london.json()["offers"])
    assert _ids(from_porto) == set()


def test_provider_id_limits_search_to_that_supplier(provider: httpx.Client) -> None:
    response = _search(provider, providerId="supplier-c")
    assert _ids(response) == {"htl-lis-budget-p2", "htl-lis-lastroom-p2"}


def test_known_supplier_without_the_category_returns_empty_complete(
    provider: httpx.Client,
) -> None:
    response = _search(provider, providerId="supplier-b")  # transport + activity only
    assert response.status_code == 200
    assert response.json()["offers"] == []
    assert response.json()["partial"] is False


def test_no_match_returns_empty_complete_result(provider: httpx.Client) -> None:
    response = _search(provider, destination="Atlantis")
    assert response.status_code == 200
    assert response.json()["offers"] == []
    assert response.json()["partial"] is False
    assert response.json()["warnings"] == []


def test_unavailable_offers_are_listed_as_unavailable(
    provider: httpx.Client, control: httpx.Client
) -> None:
    control.put("/offers/htl-lis-budget-p2", json={"available": False}).raise_for_status()
    offers = {o["id"]: o for o in _search(provider).json()["offers"]}
    assert offers["htl-lis-budget-p2"]["available"] is False
    assert offers["htl-lis-central-p2"]["available"] is True


def test_search_refreshes_expired_quotes(provider: httpx.Client, control: httpx.Client) -> None:
    before = {o["id"]: o for o in _search(provider).json()["offers"]}
    control.post("/clock/advance", json={"seconds": 901}).raise_for_status()
    now = datetime.fromisoformat(control.get("/clock").json()["now"])

    after = {o["id"]: o for o in _search(provider).json()["offers"]}

    for offer_id, offer in after.items():
        assert offer["revision"] != before[offer_id]["revision"]
        assert datetime.fromisoformat(offer["validUntil"]) > now


@pytest.mark.parametrize(
    "overrides",
    [
        {"startsOn": "2030-06-14"},  # after endsOn
        {"category": "transport"},  # origin required
        {"providerId": "supplier-z"},  # unknown supplier
        {"travelers": 0},
        {"travelers": 21},
        {"travelers": "2"},  # no string-to-int coercion
        {"travelers": 2.0},
        {"origin": None},
        {"unexpected": True},
        {"startsOn": "10/06/2030"},
    ],
)
def test_invalid_search_returns_400(provider: httpx.Client, overrides: dict[str, Any]) -> None:
    response = _search(provider, **overrides)
    assert response.status_code == 400, response.text
    assert response.json()["code"] == "BAD_REQUEST"


# --- supplier failures ---------------------------------------------------------------------


def test_failed_supplier_gives_partial_result_with_warning(
    provider: httpx.Client, control: httpx.Client
) -> None:
    _supplier(control, "supplier-c", mode="fail")

    body = _search(provider).json()

    assert {o["providerId"] for o in body["offers"]} == {"supplier-a"}
    assert body["partial"] is True
    assert [(w["providerId"], w["code"]) for w in body["warnings"]] == [
        ("supplier-c", "PROVIDER_UNAVAILABLE")
    ]


def test_rate_limited_supplier_in_multi_supplier_search_is_a_warning(
    provider: httpx.Client, control: httpx.Client
) -> None:
    _supplier(control, "supplier-c", mode="rate_limit")

    response = _search(provider)

    assert response.status_code == 200
    assert response.json()["partial"] is True
    assert [w["code"] for w in response.json()["warnings"]] == ["RATE_LIMITED"]


def test_supplier_slower_than_budget_becomes_timeout_warning(
    provider: httpx.Client, control: httpx.Client
) -> None:
    _supplier(control, "supplier-c", mode="slow", delayMs=5000)  # budget in tests: 300 ms

    started = time.monotonic()
    body = _search(provider).json()
    elapsed = time.monotonic() - started

    assert body["partial"] is True
    assert [w["code"] for w in body["warnings"]] == ["PROVIDER_TIMEOUT"]
    assert 0.3 <= elapsed < 2


def test_slow_supplier_within_budget_still_succeeds(
    provider: httpx.Client, control: httpx.Client
) -> None:
    _supplier(control, "supplier-c", mode="slow", delayMs=150)

    started = time.monotonic()
    body = _search(provider).json()

    assert time.monotonic() - started >= 0.15
    assert body["partial"] is False
    assert _ids(_search(provider)) == LISBON_HOTELS


def test_all_suppliers_failing_returns_503(provider: httpx.Client, control: httpx.Client) -> None:
    _supplier(control, "supplier-a", mode="fail")
    _supplier(control, "supplier-c", mode="rate_limit")

    response = _search(provider)

    assert response.status_code == 503
    assert response.json()["code"] == "PROVIDER_UNAVAILABLE"


def test_single_rate_limited_supplier_returns_429_with_retry_after(
    provider: httpx.Client, control: httpx.Client
) -> None:
    _supplier(control, "supplier-c", mode="rate_limit", retryAfter=3)

    response = _search(provider, providerId="supplier-c")

    assert response.status_code == 429
    assert response.json()["code"] == "RATE_LIMITED"
    assert response.headers["Retry-After"] == "3"


def test_supplier_fault_with_count_expires(provider: httpx.Client, control: httpx.Client) -> None:
    _supplier(control, "supplier-c", mode="fail", count=1)

    assert _search(provider).json()["partial"] is True
    assert _search(provider).json()["partial"] is False
