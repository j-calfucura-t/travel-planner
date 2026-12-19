"""Helpers for tests that need a trip."""

import copy
from typing import Any

import httpx

LISBON_PORTO: dict[str, Any] = {
    "name": "Lisbon and Porto",
    "origin": "London",
    "travelers": 2,
    "budget": "2500.00",
    "destinations": [
        {"name": "Lisbon", "starts_on": "2030-06-10", "ends_on": "2030-06-13"},
        {"name": "Porto", "starts_on": "2030-06-13", "ends_on": "2030-06-16"},
    ],
}


def trip_body(**overrides: Any) -> dict[str, Any]:
    body = copy.deepcopy(LISBON_PORTO)
    body.update(overrides)
    return body


def create_trip(client: httpx.Client, **overrides: Any) -> dict[str, Any]:
    response = client.post("/trips", json=trip_body(**overrides))
    assert response.status_code == 201, response.text
    trip: dict[str, Any] = response.json()
    return trip


def add_member(organizer: httpx.Client, trip_id: str, user_id: str, role: str) -> None:
    response = organizer.put(f"/trips/{trip_id}/members/{user_id}", json={"role": role})
    assert response.status_code == 200, response.text
