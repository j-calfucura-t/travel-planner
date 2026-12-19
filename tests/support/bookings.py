"""Helpers for booking tests: a trip with members and a selected hotel, and booking calls."""

from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy import create_engine, text

from tests.support.app_server import APP_TEST_DATABASE_URL, UserClientFactory
from tests.support.trips import add_member, create_trip

HOTEL = "htl-lis-central-p2"
TRAM = "act-lis-tram-p2"


@dataclass(frozen=True)
class Planned:
    trip_id: str
    item_id: str
    version: int


def plan_trip(
    as_user: UserClientFactory, user_ids: dict[str, str], offer_id: str = HOTEL
) -> Planned:
    """ana organizes, ben edits, cai views; ben selected `offer_id`."""
    ana = as_user("ana")
    trip = create_trip(ana)
    add_member(ana, trip["id"], user_ids["ben"], "editor")
    add_member(ana, trip["id"], user_ids["cai"], "viewer")
    return Planned(trip["id"], *add_item(as_user("ben"), trip["id"], offer_id, 1))


def add_item(client: httpx.Client, trip_id: str, offer_id: str, version: int) -> tuple[str, int]:
    response = client.post(
        f"/trips/{trip_id}/itinerary/items",
        json={"expected_version": version, "offer_id": offer_id},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return body["items"][-1]["id"], body["version"]


def review(client: httpx.Client, trip_id: str, item_id: str) -> dict[str, Any]:
    response = client.get(f"/trips/{trip_id}/itinerary/items/{item_id}/booking-review")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def request_booking(
    client: httpx.Client, trip_id: str, item_id: str, revision: str, amount: str
) -> httpx.Response:
    return client.post(
        f"/trips/{trip_id}/itinerary/items/{item_id}/bookings",
        json={
            "expected_offer_revision": revision,
            "expected_price": {"amount": amount, "currency": "USD"},
        },
    )


def book_reviewed(client: httpx.Client, trip_id: str, item_id: str) -> httpx.Response:
    """Review, then confirm exactly the terms shown."""
    current = review(client, trip_id, item_id)["current"]
    return request_booking(
        client, trip_id, item_id, current["revision"], current["price"]["amount"]
    )


def attempts(client: httpx.Client, trip_id: str) -> list[dict[str, Any]]:
    response = client.get(f"/trips/{trip_id}/bookings")
    assert response.status_code == 200, response.text
    rows: list[dict[str, Any]] = response.json()
    return rows


def db_rows(sql: str, **params: Any) -> list[dict[str, Any]]:
    engine = create_engine(APP_TEST_DATABASE_URL)
    try:
        with engine.connect() as conn:
            return [dict(r._mapping) for r in conn.execute(text(sql), params)]
    finally:
        engine.dispose()
