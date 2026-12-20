"""demo-lost-response: the provider books it, but its answer never arrives (US-08).

The mock commits the booking and then drops the connection. The application must not call
that failed or booked: the attempt is `unknown`, counted at risk in the budget, and
reconciliation (the worker, using the same client reference) finds the one booking.
"""

from typing import Any

from scripts.demo.harness import HOTEL, Env, Report, add_item, book_reviewed, main, new_trip

TITLE = "Lost response: the provider booked it but the answer never arrived"


def run(env: Env, report: Report) -> None:
    env.reset_provider()
    trip_id, version = new_trip(env, "Demo: lost response", {"ben": "editor"})
    ben = env.login("ben")
    item_id, _ = add_item(ben, trip_id, HOTEL, version)
    report.note(f"trip {trip_id}: ben (editor) added hotel {HOTEL}")

    env.control.put(
        "/operations/createBooking", json={"mode": "commit_then_reset", "count": 1}
    ).raise_for_status()
    response = book_reviewed(ben, trip_id, item_id)
    attempt = response.json()
    report.step(
        "ben books the hotel; the provider commits it, then drops the connection",
        "HTTP 201, attempt status `unknown` (neither failed nor booked)",
        f"HTTP {response.status_code}, status `{attempt.get('status')}`",
        response.status_code == 201 and attempt.get("status") == "unknown",
    )
    report.step(
        "what the attempt tells the user",
        "says we do not know yet whether it was booked",
        attempt.get("meaning"),
        "do not know" in str(attempt.get("meaning")),
    )
    reference = attempt["client_reference"]
    held = env.provider_bookings(reference)
    report.step(
        "provider side (via /_control): bookings for this client reference",
        "exactly 1 (it really was booked)",
        len(held),
        len(held) == 1,
    )
    budget = ben.get(f"/trips/{trip_id}/itinerary").json()["budget"]
    price = attempt["expected_price"]["amount"]
    report.step(
        "budget while the outcome is unknown",
        f"at risk {price}, confirmed 0.00",
        f"at risk {budget['at_risk']}, confirmed {budget['confirmed']}",
        budget["at_risk"] == price and budget["confirmed"] == "0.00",
    )

    def current() -> dict[str, Any]:
        row: dict[str, Any] = ben.get(f"/trips/{trip_id}/bookings/{attempt['id']}").json()
        return row

    settled = env.settle(lambda: current()["status"] == "confirmed")
    final = current()
    report.step(
        "the worker reconciles by looking the reference up (no user action)",
        "status `confirmed`",
        f"status `{final['status']}`{'' if settled else ' (timed out waiting)'}",
        final["status"] == "confirmed",
    )
    held = env.provider_bookings(reference)
    report.step(
        "provider side after reconciliation",
        "still exactly 1 booking, and it is the one the app recorded",
        f"{len(held)} booking(s); app records {final['provider_booking_id']}",
        len(held) == 1 and held[0]["id"] == final["provider_booking_id"],
    )
    events = [e["status"] for e in final["events"]]
    report.step(
        "the attempt's history (append-only)",
        "requesting → unknown → confirmed",
        " → ".join(events),
        events == ["requesting", "unknown", "confirmed"],
    )
    budget = ben.get(f"/trips/{trip_id}/itinerary").json()["budget"]
    report.step(
        "budget after reconciliation",
        f"confirmed {price}, at risk 0.00",
        f"confirmed {budget['confirmed']}, at risk {budget['at_risk']}",
        budget["confirmed"] == price and budget["at_risk"] == "0.00",
    )


if __name__ == "__main__":
    main(TITLE, run)
