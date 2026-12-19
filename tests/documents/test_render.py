"""Trip documents are rendered from a stored snapshot: deterministic, self-describing, escaped."""

import copy
from datetime import UTC, datetime
from typing import Any

from app.documents.render import render_html
from app.documents.snapshot import build_snapshot, snapshot_hash

AS_OF = datetime(2030, 6, 1, 12, 0, tzinfo=UTC)


def trip_json() -> dict[str, Any]:
    return {
        "id": "8b0c6a52-0000-4000-8000-000000000001",
        "name": "Lisbon and Porto",
        "origin": "London",
        "travelers": 2,
        "budget": "2500.00",
        "currency": "USD",
        "starts_on": "2030-06-10",
        "ends_on": "2030-06-16",
        "destinations": [
            {"position": 0, "name": "Lisbon", "starts_on": "2030-06-10", "ends_on": "2030-06-13"},
            {"position": 1, "name": "Porto", "starts_on": "2030-06-13", "ends_on": "2030-06-16"},
        ],
        "version": 3,
        "members": [],
        "my_role": "editor",
    }


def item_json(
    title: str, price: str, booking: dict[str, Any] | None, **extra: Any
) -> dict[str, Any]:
    item = {
        "id": f"item-{title}",
        "position": 0,
        "offer_id": f"offer-{title}",
        "provider_id": "supplier-a",
        "category": "accommodation",
        "title": title,
        "destination": "Lisbon",
        "origin": None,
        "starts_at": "2030-06-10T15:00:00+01:00",
        "ends_at": "2030-06-13T11:00:00+01:00",
        "travelers": 2,
        "price": {"amount": price, "currency": "USD"},
        "revision": "r1",
        "valid_until": "2030-06-01T12:15:00Z",
        "available": True,
        "restrictions": ["Non-refundable"],
        "offer": {"id": f"offer-{title}"},
        "added_by": "u",
        "added_at": "2030-06-01T11:00:00Z",
        "booking": booking,
    }
    item.update(extra)
    return item


def itinerary_json() -> dict[str, Any]:
    return {
        "trip_id": "8b0c6a52-0000-4000-8000-000000000001",
        "version": 3,
        "items": [
            item_json(
                "Central hotel",
                "420.00",
                {
                    "attempt_id": "a-1",
                    "status": "confirmed",
                    "active": True,
                    "booked_price": {"amount": "420.00", "currency": "USD"},
                },
            ),
            item_json(
                "Tram tour",
                "50.00",
                {
                    "attempt_id": "a-2",
                    "status": "failed",
                    "active": False,
                    "booked_price": {"amount": "50.00", "currency": "USD"},
                },
                category="activity",
                starts_at="2030-06-11T10:00:00+01:00",
                ends_at="2030-06-11T12:00:00+01:00",
            ),
            item_json(
                "Fado night",
                "90.00",
                None,
                category="activity",
                starts_at="2030-06-12T20:00:00+01:00",
                ends_at="2030-06-12T22:00:00+01:00",
            ),
        ],
        "issues": [
            {
                "code": "MISSING_TRANSPORT",
                "severity": "missing",
                "message": "No transport to Lisbon (from London).",
                "item_ids": [],
            }
        ],
        "budget": {
            "currency": "USD",
            "budget": "2500.00",
            "confirmed": "420.00",
            "at_risk": "0.00",
            "estimate": "140.00",
            "worst_case": "560.00",
            "remaining_after_confirmed": "2080.00",
            "remaining_worst_case": "1940.00",
            "over_budget_confirmed": False,
            "over_budget_worst_case": False,
            "worst_case_percent_of_budget": "22.40",
            "lines": [],
        },
        "rules": {"MISSING_TRANSPORT": "..."},
    }


def snapshot(**overrides: Any) -> dict[str, Any]:
    return build_snapshot(trip_json(), itinerary_json(), overrides.get("as_of", AS_OF))


def text(html: bytes) -> str:
    return html.decode("utf-8")


def test_document_contains_itinerary_costs_and_booking_statuses() -> None:
    page = text(render_html(snapshot()))

    for expected in ["Central hotel", "Tram tour", "Fado night", "420.00", "560.00", "2500.00"]:
        assert expected in page
    assert "Booked" in page  # confirmed
    assert "Booking failed" in page
    assert "Not booked (estimate)" in page
    assert "No transport to Lisbon (from London)." in page
    assert "USD" in page


def test_document_states_trip_version_and_point_in_time() -> None:
    page = text(render_html(snapshot()))
    assert "as of 2030-06-01 12:00 UTC" in page
    assert "version 3" in page
    assert "Lisbon and Porto" in page


def test_rendering_is_deterministic() -> None:
    assert render_html(snapshot()) == render_html(snapshot())
    assert render_html(snapshot()) == render_html(copy.deepcopy(snapshot()))


def test_provider_text_is_escaped() -> None:
    itinerary = itinerary_json()
    itinerary["items"][0]["title"] = "<script>alert('x')</script>"
    itinerary["items"][0]["restrictions"] = ["<img src=x onerror=alert(1)>"]

    page = text(render_html(build_snapshot(trip_json(), itinerary, AS_OF)))

    assert "<script>" not in page and "<img" not in page
    assert "&lt;script&gt;" in page


def test_snapshot_hash_ignores_request_time_but_not_content() -> None:
    earlier, later = snapshot(), snapshot(as_of=datetime(2030, 6, 2, tzinfo=UTC))
    assert snapshot_hash(earlier) == snapshot_hash(later)

    changed_itinerary = itinerary_json()
    changed_itinerary["items"][1]["booking"]["status"] = "confirmed"
    changed = build_snapshot(trip_json(), changed_itinerary, AS_OF)
    assert snapshot_hash(changed) != snapshot_hash(earlier)


def test_snapshot_keeps_what_the_document_shows_and_nothing_personal() -> None:
    snap = snapshot()
    assert snap["trip_version"] == 3
    assert snap["as_of"] == "2030-06-01T12:00:00+00:00"
    assert [i["title"] for i in snap["items"]] == ["Central hotel", "Tram tour", "Fado night"]
    assert "members" not in snap["trip"] and "my_role" not in snap["trip"]
