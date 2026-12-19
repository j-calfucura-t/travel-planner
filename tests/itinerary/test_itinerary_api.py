"""US-04/US-06 itinerary edits: server-fetched offers, versioned writes, provider failures."""

import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from tests.provider_mock.helpers import run_concurrently
from tests.support.app_server import UserClientFactory
from tests.support.trips import add_member, create_trip

pytestmark = pytest.mark.integration
HOTEL = "htl-lis-central-p2"
TRAM = "act-lis-tram-p2"


@pytest.fixture
def trip(
    as_user: UserClientFactory, user_ids: dict[str, str], control: httpx.Client
) -> dict[str, Any]:
    ana = as_user("ana")
    created = create_trip(ana)
    add_member(ana, created["id"], user_ids["ben"], "editor")
    add_member(ana, created["id"], user_ids["cai"], "viewer")
    return created


def items_path(trip: dict[str, Any]) -> str:
    return f"/trips/{trip['id']}/itinerary/items"


def add(client: httpx.Client, trip: dict[str, Any], offer_id: str, version: int) -> httpx.Response:
    return client.post(items_path(trip), json={"expected_version": version, "offer_id": offer_id})


def itinerary(client: httpx.Client, trip: dict[str, Any]) -> dict[str, Any]:
    response = client.get(f"/trips/{trip['id']}/itinerary")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def test_add_item_stores_server_fetched_offer_snapshot(
    as_user: UserClientFactory, trip: dict[str, Any], provider: httpx.Client
) -> None:
    response = add(as_user("ben"), trip, HOTEL, 1)

    assert response.status_code == 201, response.text
    [item] = response.json()["items"]
    offer = provider.get(f"/offers/{HOTEL}").json()
    assert item["offer"] == offer
    assert item["price"] == {"amount": "420.00", "currency": "USD"}


def test_client_cannot_supply_the_price(as_user: UserClientFactory, trip: dict[str, Any]) -> None:
    body = {
        "expected_version": 1,
        "offer_id": HOTEL,
        "price": {"amount": "1.00", "currency": "USD"},
    }
    assert as_user("ben").post(items_path(trip), json=body).status_code == 422


def test_add_item_bumps_version(as_user: UserClientFactory, trip: dict[str, Any]) -> None:
    ben = as_user("ben")
    assert add(ben, trip, HOTEL, 1).json()["version"] == 2
    assert ben.get(f"/trips/{trip['id']}").json()["version"] == 2


def test_add_item_stale_version_409_saves_nothing(
    as_user: UserClientFactory, trip: dict[str, Any]
) -> None:
    ben = as_user("ben")
    add(ben, trip, HOTEL, 1)

    stale = add(ben, trip, TRAM, 1)

    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "VERSION_CONFLICT"
    assert stale.json()["current"]["version"] == 2
    assert [i["offer_id"] for i in stale.json()["current"]["items"]] == [HOTEL]
    assert [i["offer_id"] for i in itinerary(ben, trip)["items"]] == [HOTEL]


def test_concurrent_adds_same_version_one_wins(
    as_user: UserClientFactory, trip: dict[str, Any]
) -> None:
    offers = [
        HOTEL,
        TRAM,
        "act-lis-fado-p2",
        "act-lis-sintra-p2",
        "htl-lis-budget-p2",
        "flt-lon-lis-am-p2",
    ]
    clients = [as_user("ben") for _ in offers]

    responses = run_concurrently(len(offers), lambda i: add(clients[i], trip, offers[i], 1))

    assert Counter(r.status_code for r in responses) == {201: 1, 409: len(offers) - 1}
    assert len(itinerary(clients[0], trip)["items"]) == 1


def test_remove_item(as_user: UserClientFactory, trip: dict[str, Any]) -> None:
    ben = as_user("ben")
    add(ben, trip, HOTEL, 1)
    first = add(ben, trip, TRAM, 2).json()["items"][0]

    response = ben.delete(f"{items_path(trip)}/{first['id']}", params={"expected_version": 3})

    assert response.status_code == 200, response.text
    assert response.json()["version"] == 4
    assert [i["offer_id"] for i in response.json()["items"]] == [TRAM]


def test_remove_item_with_stale_version_is_409(
    as_user: UserClientFactory, trip: dict[str, Any]
) -> None:
    ben = as_user("ben")
    item = add(ben, trip, HOTEL, 1).json()["items"][0]

    response = ben.delete(f"{items_path(trip)}/{item['id']}", params={"expected_version": 1})

    assert response.status_code == 409
    assert len(itinerary(ben, trip)["items"]) == 1


def test_remove_item_of_another_trip_is_404(
    as_user: UserClientFactory, trip: dict[str, Any]
) -> None:
    ben = as_user("ben")
    other = create_trip(ben, name="Ben's own trip")
    foreign = add(ben, other, HOTEL, 1).json()["items"][0]

    response = ben.delete(f"{items_path(trip)}/{foreign['id']}", params={"expected_version": 1})

    assert response.status_code == 404


def test_reorder_items(as_user: UserClientFactory, trip: dict[str, Any]) -> None:
    ben = as_user("ben")
    add(ben, trip, HOTEL, 1)
    hotel, tram = add(ben, trip, TRAM, 2).json()["items"]

    response = ben.put(
        f"/trips/{trip['id']}/itinerary/order",
        json={"expected_version": 3, "item_ids": [tram["id"], hotel["id"]]},
    )

    assert response.status_code == 200, response.text
    assert [i["offer_id"] for i in response.json()["items"]] == [TRAM, HOTEL]
    assert [i["offer_id"] for i in itinerary(ben, trip)["items"]] == [TRAM, HOTEL]


def test_reorder_must_list_exactly_current_items(
    as_user: UserClientFactory, trip: dict[str, Any]
) -> None:
    ben = as_user("ben")
    add(ben, trip, HOTEL, 1)
    hotel, tram = add(ben, trip, TRAM, 2).json()["items"]
    path = f"/trips/{trip['id']}/itinerary/order"

    for ids in ([hotel["id"]], [hotel["id"], tram["id"], hotel["id"]]):
        response = ben.put(path, json={"expected_version": 3, "item_ids": ids})
        assert response.status_code == 422, response.text
        assert response.json()["error"]["code"] == "ITEMS_MISMATCH"


def test_unknown_offer_is_422(as_user: UserClientFactory, trip: dict[str, Any]) -> None:
    ben = as_user("ben")
    response = add(ben, trip, "no-such-offer", 1)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "OFFER_NOT_FOUND"
    assert itinerary(ben, trip)["version"] == 1


@pytest.mark.parametrize("offer_id", ["..", "a/b"])
def test_odd_offer_ids_are_422_not_found(
    as_user: UserClientFactory, trip: dict[str, Any], offer_id: str
) -> None:
    response = add(as_user("ben"), trip, offer_id, 1)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "OFFER_NOT_FOUND"


def test_quote_already_expired_by_app_clock_is_added_and_flagged(
    as_user: UserClientFactory, trip: dict[str, Any], control: httpx.Client
) -> None:
    """Expiry is a booking-time rule (re-quoted in the booking review); planning keeps the
    item and flags it. The provider quotes on a clock an hour behind the app's."""
    an_hour_ago = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    control.put("/clock", json={"now": an_hour_ago, "frozen": True}).raise_for_status()
    control.put(f"/offers/{HOTEL}", json={"validForSeconds": 60}).raise_for_status()
    ben = as_user("ben")

    response = add(ben, trip, HOTEL, 1)

    assert response.status_code == 201, response.text
    body = itinerary(ben, trip)
    assert "QUOTE_EXPIRED" in {i["code"] for i in body["issues"]}
    assert body["budget"]["lines"][0]["quote_expired"] is True


def test_unavailable_offer_rejected(
    as_user: UserClientFactory, trip: dict[str, Any], control: httpx.Client
) -> None:
    control.put(f"/offers/{HOTEL}", json={"available": False}).raise_for_status()
    response = add(as_user("ben"), trip, HOTEL, 1)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "OFFER_UNAVAILABLE"


def test_wrong_party_size_rejected(as_user: UserClientFactory, trip: dict[str, Any]) -> None:
    response = add(as_user("ben"), trip, "htl-lis-central-p3", 1)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "TRAVELERS_MISMATCH"


def test_provider_unavailable_returns_503_and_saves_nothing(
    as_user: UserClientFactory, trip: dict[str, Any], control: httpx.Client
) -> None:
    control.put("/operations/getOffer", json={"mode": "unavailable"}).raise_for_status()
    ben = as_user("ben")

    response = add(ben, trip, HOTEL, 1)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "PROVIDER_UNAVAILABLE"
    assert itinerary(ben, trip)["version"] == 1
    assert itinerary(ben, trip)["items"] == []


def test_provider_rate_limit_returns_503_with_retry_after(
    as_user: UserClientFactory, trip: dict[str, Any], control: httpx.Client
) -> None:
    control.put("/operations/getOffer", json={"mode": "rate_limit", "retryAfter": 3})

    response = add(as_user("ben"), trip, HOTEL, 1)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "PROVIDER_RATE_LIMITED"
    assert response.json()["retry_after"] == 3
    assert response.headers["Retry-After"] == "3"


def test_provider_timeout_returns_503_quickly(
    as_user: UserClientFactory, trip: dict[str, Any], control: httpx.Client
) -> None:
    control.put("/operations/getOffer", json={"mode": "delay", "delayMs": 3000, "count": 1})
    ben = as_user("ben")

    started = time.monotonic()
    response = add(ben, trip, HOTEL, 1)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "PROVIDER_TIMEOUT"
    assert time.monotonic() - started < 2.5  # app read timeout in tests: 1 s
    assert itinerary(ben, trip)["items"] == []


def test_itinerary_includes_issues_budget_and_rules(
    as_user: UserClientFactory, trip: dict[str, Any]
) -> None:
    ben = as_user("ben")
    add(ben, trip, HOTEL, 1)

    body = itinerary(as_user("cai"), trip)  # viewers can read it

    assert body["budget"]["estimate"] == "420.00"
    assert body["budget"]["worst_case"] == "420.00"
    assert body["budget"]["remaining_worst_case"] == "2080.00"
    assert body["budget"]["worst_case_percent_of_budget"] == "16.80"
    assert body["budget"]["currency"] == "USD"
    assert [line["bucket"] for line in body["budget"]["lines"]] == ["estimate"]
    issue_codes = {i["code"] for i in body["issues"]}
    assert {"MISSING_TRANSPORT", "MISSING_ACCOMMODATION"} <= issue_codes  # nothing for Porto yet
    assert set(body["rules"]) >= issue_codes


def test_saved_itinerary_survives_reopen(as_user: UserClientFactory, trip: dict[str, Any]) -> None:
    add(as_user("ben"), trip, HOTEL, 1)
    assert [i["offer_id"] for i in itinerary(as_user("ben"), trip)["items"]] == [HOTEL]
