"""US-03: trip-scoped search shows complete, partial, empty and failed results, freshness,
and options ranked against the current plan. Prices are quotes, never bookings."""

from datetime import datetime
from typing import Any

import httpx
import pytest

from tests.support.app_server import UserClientFactory
from tests.support.bookings import TRAM, Planned, add_item, plan_trip
from tests.support.trips import create_trip

pytestmark = pytest.mark.integration


@pytest.fixture
def planned(as_user: UserClientFactory, user_ids: dict[str, str], control: httpx.Client) -> Planned:
    return plan_trip(as_user, user_ids)  # Lisbon 06-10..13, Porto 06-13..16, 2 travelers, hotel


def search(client: httpx.Client, trip_id: str, category: str, destination: int) -> dict[str, Any]:
    response = client.get(
        f"/trips/{trip_id}/search", params={"category": category, "destination": destination}
    )
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def ids(body: dict[str, Any]) -> list[str]:
    return [r["offer_id"] for r in body["results"]]


def test_search_uses_trip_window_travelers_and_origin(
    as_user: UserClientFactory, planned: Planned
) -> None:
    cai = as_user("cai")  # viewers can search

    to_porto = search(cai, planned.trip_id, "transport", 1)
    to_lisbon = search(cai, planned.trip_id, "transport", 0)

    assert to_porto["query"] == {
        "category": "transport",
        "destination": "Porto",
        "destination_position": 1,
        "origin": "Lisbon",  # the previous destination
        "starts_on": "2030-06-13",
        "ends_on": "2030-06-16",
        "travelers": 2,
    }
    assert ids(to_porto) == ["trn-lis-opo-p2"]
    assert to_lisbon["query"]["origin"] == "London"  # the trip's home origin
    assert set(ids(to_lisbon)) == {"flt-lon-lis-am-p2", "flt-lon-lis-pm-p2"}


def test_complete_search_reports_freshness(as_user: UserClientFactory, planned: Planned) -> None:
    body = search(as_user("ben"), planned.trip_id, "accommodation", 0)

    assert body["status"] == "complete"
    assert body["warnings"] == [] and body["failure"] is None
    assert body["searched_at"] and body["retrieved_at"]
    earliest = min(datetime.fromisoformat(r["valid_until"]) for r in body["results"])
    assert datetime.fromisoformat(body["quotes_valid_until"]) == earliest


def test_partial_search_reports_warnings(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    control.put("/suppliers/supplier-c", json={"mode": "fail"}).raise_for_status()

    body = search(as_user("ben"), planned.trip_id, "accommodation", 0)

    assert body["status"] == "partial"
    assert [(w["provider_id"], w["code"]) for w in body["warnings"]] == [
        ("supplier-c", "PROVIDER_UNAVAILABLE")
    ]
    assert body["results"]  # the other supplier's options stay useful


def test_empty_search_status(
    as_user: UserClientFactory, control: httpx.Client, user_ids: dict[str, str]
) -> None:
    ana = as_user("ana")
    madrid = create_trip(
        ana,
        destinations=[{"name": "Madrid", "starts_on": "2030-06-16", "ends_on": "2030-06-18"}],
    )

    body = search(ana, madrid["id"], "accommodation", 0)

    assert (body["status"], body["results"], body["warnings"]) == ("empty", [], [])


def test_failed_search_status(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    for supplier in ["supplier-a", "supplier-c"]:
        control.put(f"/suppliers/{supplier}", json={"mode": "fail"}).raise_for_status()

    body = search(as_user("ben"), planned.trip_id, "accommodation", 0)

    assert body["status"] == "failed"
    assert body["failure"]["code"] == "PROVIDER_UNAVAILABLE"
    assert body["failure"]["message"]
    assert body["results"] == [] and body["searched_at"] is None


def test_rate_limited_search_reports_retry_after(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    control.put(
        "/operations/searchOffers", json={"mode": "rate_limit", "retryAfter": 4, "count": 1}
    ).raise_for_status()

    body = search(as_user("ben"), planned.trip_id, "accommodation", 0)

    assert body["status"] == "failed"
    assert (body["failure"]["code"], body["failure"]["retry_after"]) == ("RATE_LIMITED", 4)


def test_results_are_quotes_not_bookings(as_user: UserClientFactory, planned: Planned) -> None:
    body = search(as_user("ben"), planned.trip_id, "accommodation", 0)

    assert "not bookings" in body["notice"] and "nothing is booked" in body["notice"]
    for result in body["results"]:
        assert result["price"]["currency"] == "USD"
        assert result["valid_until"] and result["restrictions"] is not None
        assert "status" not in result and "booking" not in result


def test_results_ranked_against_current_itinerary(
    as_user: UserClientFactory, planned: Planned
) -> None:
    ben = as_user("ben")
    add_item(ben, planned.trip_id, TRAM, planned.version)  # 06-11 10:00-12:00

    body = search(ben, planned.trip_id, "activity", 0)

    by_id = {r["offer_id"]: r for r in body["results"]}
    assert [r["rank"] for r in body["results"]] == list(range(1, len(body["results"]) + 1))
    assert by_id["act-lis-fado-p2"]["conflicts"]  # 11:00-13:00 overlaps the tram
    assert any("Overlaps" in reason for reason in by_id["act-lis-fado-p2"]["reasons"])
    assert by_id["act-lis-sintra-p2"]["conflicts"] == []
    assert by_id["act-lis-sintra-p2"]["rank"] < by_id["act-lis-fado-p2"]["rank"]


@pytest.mark.parametrize(
    "params", [{"category": "activity", "destination": 5}, {"category": "cruise", "destination": 0}]
)
def test_invalid_search_is_422(
    as_user: UserClientFactory, planned: Planned, params: dict[str, Any]
) -> None:
    response = as_user("ben").get(f"/trips/{planned.trip_id}/search", params=params)
    assert response.status_code == 422, response.text
