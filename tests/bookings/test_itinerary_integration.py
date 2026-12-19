"""Bookings in the plan: statuses beside each item, booked prices in the budget, and booked
items protected from removal (US-05, US-08)."""

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from tests.provider_mock.helpers import run_concurrently
from tests.support.app_server import UserClientFactory
from tests.support.bookings import (
    HOTEL,
    TRAM,
    Planned,
    add_item,
    attempts,
    book_reviewed,
    plan_trip,
    request_booking,
    review,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def planned(as_user: UserClientFactory, user_ids: dict[str, str], control: httpx.Client) -> Planned:
    return plan_trip(as_user, user_ids)


def itinerary(client: httpx.Client, trip_id: str) -> dict[str, Any]:
    response = client.get(f"/trips/{trip_id}/itinerary")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def remove(client: httpx.Client, trip_id: str, item_id: str, version: int) -> httpx.Response:
    return client.delete(
        f"/trips/{trip_id}/itinerary/items/{item_id}", params={"expected_version": version}
    )


def test_partial_booking_both_outcomes_visible_with_next_steps(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    ben = as_user("ben")
    tram_id, _ = add_item(ben, planned.trip_id, TRAM, planned.version)
    control.put(
        f"/offers/{TRAM}/outcome", json={"status": "failed", "failureCode": "SUPPLIER_DECLINED"}
    ).raise_for_status()

    assert book_reviewed(ben, planned.trip_id, planned.item_id).json()["status"] == "confirmed"
    assert book_reviewed(ben, planned.trip_id, tram_id).json()["status"] == "failed"

    by_item = {a["item_id"]: a for a in attempts(as_user("cai"), planned.trip_id)}
    assert by_item[planned.item_id]["status"] == "confirmed"
    assert by_item[tram_id]["failure"]["code"] == "SUPPLIER_DECLINED"
    assert by_item[tram_id]["next_steps"]
    body = itinerary(as_user("cai"), planned.trip_id)
    status_of = {i["id"]: i["booking"]["status"] for i in body["items"]}
    assert status_of == {planned.item_id: "confirmed", tram_id: "failed"}
    assert body["budget"]["confirmed"] == "420.00"
    assert body["budget"]["estimate"] == "50.00"  # the declined tram is still selected


def test_budget_keeps_booked_price_after_provider_price_change(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    book_reviewed(as_user("ben"), planned.trip_id, planned.item_id)
    control.put(f"/offers/{HOTEL}", json={"price": "999.00"}).raise_for_status()

    budget = itinerary(as_user("ben"), planned.trip_id)["budget"]

    assert (budget["confirmed"], budget["at_risk"], budget["estimate"]) == (
        "420.00",
        "0.00",
        "0.00",
    )
    assert budget["lines"][0]["bucket"] == "confirmed"


def test_uncertain_booking_counts_at_risk_at_the_price_sent(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    ben = as_user("ben")
    shown = review(ben, planned.trip_id, planned.item_id)["current"]
    control.put("/operations/createBooking", json={"mode": "commit_then_reset", "count": 1})
    request_booking(ben, planned.trip_id, planned.item_id, shown["revision"], "420.00")

    body = itinerary(ben, planned.trip_id)

    assert body["items"][0]["booking"]["status"] == "unknown"
    assert (body["budget"]["confirmed"], body["budget"]["at_risk"]) == ("0.00", "420.00")


def test_cannot_remove_item_with_active_booking(
    as_user: UserClientFactory, planned: Planned
) -> None:
    ben = as_user("ben")
    book_reviewed(ben, planned.trip_id, planned.item_id)

    response = remove(ben, planned.trip_id, planned.item_id, planned.version)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "BOOKING_ACTIVE"
    body = itinerary(ben, planned.trip_id)
    assert [i["id"] for i in body["items"]] == [planned.item_id]
    assert body["version"] == planned.version


def test_removing_item_after_failure_keeps_booking_history(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    ben = as_user("ben")
    control.put(f"/offers/{HOTEL}/outcome", json={"status": "failed"}).raise_for_status()
    book_reviewed(ben, planned.trip_id, planned.item_id)

    assert remove(ben, planned.trip_id, planned.item_id, planned.version).status_code == 200

    [attempt] = attempts(ben, planned.trip_id)
    assert attempt["status"] == "failed"
    assert attempt["item_title"]


def test_booked_item_not_flagged_quote_expired(
    as_user: UserClientFactory, user_ids: dict[str, str], control: httpx.Client
) -> None:
    an_hour_ago = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    control.put("/clock", json={"now": an_hour_ago, "frozen": True}).raise_for_status()
    control.put(f"/offers/{HOTEL}", json={"validForSeconds": 60}).raise_for_status()
    planned = plan_trip(as_user, user_ids)  # quote already past validUntil by the app's clock
    ben = as_user("ben")
    assert "QUOTE_EXPIRED" in {i["code"] for i in itinerary(ben, planned.trip_id)["issues"]}

    assert book_reviewed(ben, planned.trip_id, planned.item_id).json()["status"] == "confirmed"

    assert "QUOTE_EXPIRED" not in {i["code"] for i in itinerary(ben, planned.trip_id)["issues"]}


def test_concurrent_remove_and_book_never_both_succeed(
    as_user: UserClientFactory, planned: Planned
) -> None:
    ben, ana = as_user("ben"), as_user("ana")
    shown = review(ben, planned.trip_id, planned.item_id)["current"]

    book, removal = run_concurrently(
        2,
        lambda i: (
            request_booking(ben, planned.trip_id, planned.item_id, shown["revision"], "420.00")
            if i == 0
            else remove(ana, planned.trip_id, planned.item_id, planned.version)
        ),
    )

    assert not (book.status_code == 201 and removal.status_code == 200), (book.text, removal.text)
    assert (book.status_code, removal.status_code) in {(201, 409), (404, 200)}
