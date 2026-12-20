"""demo-price-change: current terms are confirmed before booking (US-07, US-05).

The hotel's price rises after it was added. Review shows the change; booking at the old terms
is refused by the provider with nothing booked; booking the new terms after confirming them
succeeds at the new price, and that price stays put when the provider's price moves again.
An option that became unavailable cannot be booked.
"""

from typing import Any

import httpx

from scripts.demo.harness import HOTEL, Env, Report, add_item, main, new_trip

TITLE = "Price change: new terms need confirmation; the booked price is kept"
TRAM = "act-lis-tram-p2"


def _book(client: httpx.Client, trip_id: str, item_id: str, revision: str, amount: str) -> Any:
    return client.post(
        f"/trips/{trip_id}/itinerary/items/{item_id}/bookings",
        json={
            "expected_offer_revision": revision,
            "expected_price": {"amount": amount, "currency": "USD"},
        },
    ).json()


def run(env: Env, report: Report) -> None:
    env.reset_provider()
    trip_id, version = new_trip(env, "Demo: price change", {"ben": "editor"})
    ben = env.login("ben")
    hotel_id, version = add_item(ben, trip_id, HOTEL, version)
    tram_id, version = add_item(ben, trip_id, TRAM, version)
    quoted = ben.get(f"/trips/{trip_id}/itinerary").json()["items"][0]["price"]["amount"]
    report.note(f"trip {trip_id}: ben added {HOTEL} quoted at {quoted} and {TRAM}")

    env.control.put(f"/offers/{HOTEL}", json={"price": "465.00"}).raise_for_status()
    review = ben.get(f"/trips/{trip_id}/itinerary/items/{hotel_id}/booking-review").json()
    report.step(
        "the provider raises the hotel to 465.00; ben opens the booking review",
        f"price change flagged: quoted {quoted}, now 465.00, confirmation needed",
        f"changes {review['changes']}, quoted {review['quoted']['price']['amount']}, "
        f"now {review['current']['price']['amount']}, "
        f"needs_confirmation={review['needs_confirmation']}",
        review["changes"] == ["price"]
        and review["current"]["price"]["amount"] == "465.00"
        and review["needs_confirmation"] is True,
    )

    stale = _book(ben, trip_id, hotel_id, review["quoted"]["revision"], quoted)
    report.step(
        "ben books at the old terms anyway (stale revision and price)",
        "`rejected_changed`: nothing booked",
        f"`{stale.get('status')}`: {stale.get('meaning')}",
        stale.get("status") == "rejected_changed",
    )
    report.step(
        "provider side for that attempt",
        "0 bookings",
        len(env.provider_bookings(stale.get("client_reference"))),
        len(env.provider_bookings(stale.get("client_reference"))) == 0,
    )

    current = review["current"]
    booked = _book(ben, trip_id, hotel_id, current["revision"], current["price"]["amount"])
    accepted = (booked.get("accepted_offer") or {}).get("price", {}).get("amount")
    report.step(
        "ben confirms the new terms (465.00) and books",
        "`confirmed`, booked price 465.00, the accepted offer kept with it",
        f"`{booked.get('status')}`, booked price {booked.get('booked_price', {}).get('amount')}, "
        f"accepted offer price {accepted}",
        booked.get("status") == "confirmed"
        and booked["booked_price"]["amount"] == "465.00"
        and accepted == "465.00",
    )

    env.control.put(f"/offers/{HOTEL}", json={"price": "510.00"}).raise_for_status()
    after = ben.get(f"/trips/{trip_id}/bookings/{booked['id']}").json()
    budget = ben.get(f"/trips/{trip_id}/itinerary").json()["budget"]
    report.step(
        "later the provider's price moves to 510.00",
        "the booking and the budget still say 465.00 confirmed",
        f"booking {after['booked_price']['amount']}, budget confirmed {budget['confirmed']}",
        after["booked_price"]["amount"] == "465.00" and budget["confirmed"] == "465.00",
    )

    env.control.put(f"/offers/{TRAM}", json={"available": False}).raise_for_status()
    review = ben.get(f"/trips/{trip_id}/itinerary/items/{tram_id}/booking-review").json()
    report.step(
        "the tram tour becomes unavailable; ben opens its review",
        "not bookable, availability change flagged",
        f"bookable={review['bookable']}, changes {review['changes']}",
        review["bookable"] is False and "availability" in review["changes"],
    )
    current = review["current"]
    attempt = _book(ben, trip_id, tram_id, current["revision"], current["price"]["amount"])
    report.step(
        "ben tries to book it anyway (bypassing the UI)",
        "`rejected_unavailable`: never presented as booked",
        f"`{attempt.get('status')}`: {attempt.get('meaning')}",
        attempt.get("status") == "rejected_unavailable",
    )


if __name__ == "__main__":
    main(TITLE, run)
