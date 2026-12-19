"""Small helpers shared by provider mock tests."""

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import uuid4

import httpx

HOTEL = "htl-lis-central-p2"  # 3 nights, 1 room, 420.00 (matches the contract example)
ACTIVITY = "act-lis-tram-p2"  # 2 x 25.00 = 50.00
LAST_ROOM = "htl-lis-lastroom-p2"  # inventory 1


def new_key() -> str:
    return f"key-{uuid4()}"


def new_ref() -> str:
    return f"ref-{uuid4()}"


def current_offer(client: httpx.Client, offer_id: str) -> dict[str, Any]:
    response = client.get(f"/offers/{offer_id}")
    assert response.status_code == 200, response.text
    offer: dict[str, Any] = response.json()
    return offer


def booking_body(offer: dict[str, Any], reference: str | None = None) -> dict[str, Any]:
    return {
        "clientReference": reference or new_ref(),
        "offerId": offer["id"],
        "expectedOfferRevision": offer["revision"],
        "expectedPrice": dict(offer["price"]),
    }


def post_booking(client: httpx.Client, body: dict[str, Any], key: str) -> httpx.Response:
    return client.post("/bookings", json=body, headers={"Idempotency-Key": key})


def bookings_in_mock(control: httpx.Client) -> list[dict[str, Any]]:
    response = control.get("/bookings")
    response.raise_for_status()
    rows: list[dict[str, Any]] = response.json()
    return rows


def run_concurrently[T](n: int, fn: Callable[[int], T]) -> list[T]:
    """Run fn(i) in n threads released at the same instant by a barrier."""
    barrier = threading.Barrier(n)

    def task(i: int) -> T:
        barrier.wait()
        return fn(i)

    with ThreadPoolExecutor(max_workers=n) as pool:
        return list(pool.map(task, range(n)))
