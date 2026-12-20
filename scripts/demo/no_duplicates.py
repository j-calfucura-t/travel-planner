"""demo-no-duplicates: double clicks and retries never book twice (US-08).

Five people press "Book" on the same option at the same moment: one attempt is created and
the others get that same attempt back. Then the provider is busy (429): nothing is booked
yet, and the worker retries the identical request with the same Idempotency-Key until the
provider accepts it, still one booking.
"""

import threading
from typing import Any

import httpx

from scripts.demo.harness import HOTEL, Env, Report, add_item, main, new_trip

TITLE = "No duplicates: simultaneous clicks and provider retries make one booking"
TRAM = "act-lis-tram-p2"  # a Lisbon activity for 2 travelers
CLICKS = 5


def _attempts_for(client: httpx.Client, trip_id: str, item_id: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = client.get(f"/trips/{trip_id}/bookings").json()
    return [a for a in rows if a["item_id"] == item_id]


def run(env: Env, report: Report) -> None:
    env.reset_provider()
    trip_id, version = new_trip(env, "Demo: no duplicates", {"ben": "editor"})
    ben = env.login("ben")
    hotel_id, version = add_item(ben, trip_id, HOTEL, version)
    tram_id, version = add_item(ben, trip_id, TRAM, version)
    report.note(f"trip {trip_id}: ben (editor) added {HOTEL} and {TRAM}")

    # --- Simultaneous clicks -----------------------------------------------------------------
    review = ben.get(f"/trips/{trip_id}/itinerary/items/{hotel_id}/booking-review").json()
    terms = {
        "expected_offer_revision": review["current"]["revision"],
        "expected_price": {"amount": review["current"]["price"]["amount"], "currency": "USD"},
    }
    clients = [env.login("ben") if i % 2 else env.login("ana") for i in range(CLICKS)]
    start = threading.Barrier(CLICKS)
    results: list[tuple[int, str]] = []

    def click(client: httpx.Client) -> None:
        start.wait()
        response = client.post(f"/trips/{trip_id}/itinerary/items/{hotel_id}/bookings", json=terms)
        results.append((response.status_code, response.json().get("id", "?")))

    threads = [threading.Thread(target=click, args=(c,)) for c in clients]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    codes = sorted(code for code, _ in results)
    ids = {attempt_id for _, attempt_id in results}
    report.step(
        f"{CLICKS} simultaneous 'Book' requests for the hotel (ana and ben, same terms)",
        "one 201 (created) and the rest 200, all naming the same attempt",
        f"codes {codes}, {len(ids)} distinct attempt id(s)",
        codes == [200] * (CLICKS - 1) + [201] and len(ids) == 1,
    )
    hotel_attempts = _attempts_for(ben, trip_id, hotel_id)
    report.step(
        "booking attempts recorded for the hotel",
        "exactly 1",
        len(hotel_attempts),
        len(hotel_attempts) == 1,
    )
    reference = hotel_attempts[0]["client_reference"] if hotel_attempts else "?"
    held = env.provider_bookings(reference)
    report.step(
        "provider side (via /_control): bookings for that client reference",
        "exactly 1",
        len(held),
        len(held) == 1,
    )

    # --- Provider busy, then retried ---------------------------------------------------------
    env.control.put(
        "/operations/createBooking", json={"mode": "rate_limit", "retryAfter": 1, "count": 1}
    ).raise_for_status()
    review = ben.get(f"/trips/{trip_id}/itinerary/items/{tram_id}/booking-review").json()
    response = ben.post(
        f"/trips/{trip_id}/itinerary/items/{tram_id}/bookings",
        json={
            "expected_offer_revision": review["current"]["revision"],
            "expected_price": {"amount": review["current"]["price"]["amount"], "currency": "USD"},
        },
    )
    attempt = response.json()
    report.step(
        "ben books the tram tour while the provider answers 429 (busy)",
        "status `not_accepted`: nothing booked yet, retried automatically",
        f"HTTP {response.status_code}, status `{attempt.get('status')}`: {attempt.get('meaning')}",
        attempt.get("status") == "not_accepted",
    )
    reference = attempt.get("client_reference", "?")
    report.step(
        "provider side right after the 429",
        "0 bookings for this reference",
        len(env.provider_bookings(reference)),
        len(env.provider_bookings(reference)) == 0,
    )

    def tram() -> dict[str, Any]:
        row: dict[str, Any] = ben.get(f"/trips/{trip_id}/bookings/{attempt['id']}").json()
        return row

    settled = env.settle(lambda: tram()["status"] == "confirmed")
    final = tram()
    report.step(
        "the worker retries the identical request (same Idempotency-Key and body)",
        "status `confirmed`",
        f"status `{final['status']}`{'' if settled else ' (timed out waiting)'}",
        final["status"] == "confirmed",
    )
    held = env.provider_bookings(reference)
    events = " → ".join(e["status"] for e in final["events"])
    report.step(
        "provider side and history after the retry",
        "exactly 1 booking; requesting → not_accepted → confirmed",
        f"{len(held)} booking(s); {events}",
        len(held) == 1 and events == "requesting → not_accepted → confirmed",
    )


if __name__ == "__main__":
    main(TITLE, run)
