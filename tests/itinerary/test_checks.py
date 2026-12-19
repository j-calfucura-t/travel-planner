"""US-04: missing information, expired prices and schedule conflicts (pure, simplified rules)."""

from dataclasses import replace
from datetime import date, datetime

from app.itinerary.checks import RULES, DestinationWindow, ItemFacts, TripFacts, find_issues

NOW = datetime.fromisoformat("2030-06-01T12:00:00+00:00")
TRIP = TripFacts(
    travelers=2,
    origin="London",
    destinations=(
        DestinationWindow("Lisbon", date(2030, 6, 10), date(2030, 6, 13)),
        DestinationWindow("Porto", date(2030, 6, 13), date(2030, 6, 16)),
    ),
)


def facts(
    item_id: str,
    category: str,
    destination: str,
    starts: str,
    ends: str,
    *,
    origin: str | None = None,
) -> ItemFacts:
    return ItemFacts(
        item_id=item_id,
        category=category,
        title=item_id,
        destination=destination,
        origin=origin,
        starts_at=datetime.fromisoformat(starts),
        ends_at=datetime.fromisoformat(ends),
        travelers=2,
        valid_until=datetime.fromisoformat("2030-06-01T12:15:00+00:00"),
        available=True,
        booked=False,
    )


# A plan with nothing missing and nothing conflicting.
COMPLETE = [
    facts(
        "flight",
        "transport",
        "Lisbon",
        "2030-06-10T09:00+01:00",
        "2030-06-10T11:45+01:00",
        origin="London",
    ),
    facts(
        "hotel-lis", "accommodation", "Lisbon", "2030-06-10T15:00+01:00", "2030-06-13T11:00+01:00"
    ),
    facts("tram", "activity", "Lisbon", "2030-06-11T10:00+01:00", "2030-06-11T12:00+01:00"),
    facts(
        "train",
        "transport",
        "Porto",
        "2030-06-13T12:00+01:00",
        "2030-06-13T14:55+01:00",
        origin="Lisbon",
    ),
    facts(
        "hotel-opo", "accommodation", "Porto", "2030-06-13T15:00+01:00", "2030-06-16T09:00+01:00"
    ),
]


def codes(issues: list) -> list[tuple[str, tuple[str, ...]]]:  # type: ignore[type-arg]
    return [(i.code, i.item_ids) for i in issues]


def without(*ids: str) -> list[ItemFacts]:
    return [f for f in COMPLETE if f.item_id not in ids]


def test_complete_plan_has_no_issues() -> None:
    assert find_issues(TRIP, COMPLETE, NOW) == []


def test_overlapping_activities_flagged() -> None:
    fado = facts("fado", "activity", "Lisbon", "2030-06-11T11:00+01:00", "2030-06-11T13:00+01:00")
    assert codes(find_issues(TRIP, [*COMPLETE, fado], NOW)) == [("OVERLAP", ("tram", "fado"))]


def test_activity_during_hotel_stay_not_flagged() -> None:
    assert not [i for i in find_issues(TRIP, COMPLETE, NOW) if i.code == "OVERLAP"]


def test_overlapping_hotels_flagged() -> None:
    second = facts(
        "hotel-2", "accommodation", "Lisbon", "2030-06-12T15:00+01:00", "2030-06-13T11:00+01:00"
    )
    assert ("OVERLAP", ("hotel-lis", "hotel-2")) in codes(
        find_issues(TRIP, [*COMPLETE, second], NOW)
    )


def test_back_to_back_is_not_overlap() -> None:
    next_one = facts(
        "walk", "activity", "Lisbon", "2030-06-11T12:00+01:00", "2030-06-11T13:00+01:00"
    )
    assert find_issues(TRIP, [*COMPLETE, next_one], NOW) == []


def test_offsets_compared_as_instants() -> None:
    """09:30Z-10:30Z overlaps the tram (09:00Z-11:00Z) even though the wall clocks differ."""
    call = facts("call", "activity", "Lisbon", "2030-06-11T11:30+02:00", "2030-06-11T12:30+02:00")
    assert codes(find_issues(TRIP, [*COMPLETE, call], NOW)) == [("OVERLAP", ("tram", "call"))]


def test_expired_quote_flagged_from_valid_until_on() -> None:
    tram = next(f for f in COMPLETE if f.item_id == "tram")
    at_expiry = datetime.fromisoformat("2030-06-01T12:15:00+00:00")
    just_before = datetime.fromisoformat("2030-06-01T12:14:59+00:00")

    assert ("QUOTE_EXPIRED", ("tram",)) in codes(find_issues(TRIP, COMPLETE, at_expiry))
    assert find_issues(TRIP, COMPLETE, just_before) == []
    booked = [replace(f, booked=True) if f is tram else f for f in COMPLETE]
    assert ("QUOTE_EXPIRED", ("tram",)) not in codes(find_issues(TRIP, booked, at_expiry))


def test_unavailable_flagged() -> None:
    items = [replace(f, available=False) if f.item_id == "tram" else f for f in COMPLETE]
    assert codes(find_issues(TRIP, items, NOW)) == [("UNAVAILABLE", ("tram",))]


def test_travelers_mismatch_flagged() -> None:
    items = [replace(f, travelers=3) if f.item_id == "tram" else f for f in COMPLETE]
    assert codes(find_issues(TRIP, items, NOW)) == [("TRAVELERS_MISMATCH", ("tram",))]


def test_item_outside_destination_window_flagged() -> None:
    late = facts("late", "activity", "Lisbon", "2030-06-14T10:00+01:00", "2030-06-14T11:00+01:00")
    madrid = facts(
        "madrid", "activity", "Madrid", "2030-06-14T10:00+02:00", "2030-06-14T11:00+02:00"
    )
    issues = codes(find_issues(TRIP, [*COMPLETE, late, madrid], NOW))
    assert ("OUTSIDE_TRIP_PLAN", ("late",)) in issues
    assert ("OUTSIDE_TRIP_PLAN", ("madrid",)) in issues


def test_missing_accommodation_nights_flagged() -> None:
    short = facts(
        "hotel-lis", "accommodation", "Lisbon", "2030-06-10T15:00+01:00", "2030-06-12T11:00+01:00"
    )
    items = [short if f.item_id == "hotel-lis" else f for f in COMPLETE]

    issues = find_issues(TRIP, items, NOW)

    assert codes(issues) == [("MISSING_ACCOMMODATION", ())]
    assert "Lisbon" in issues[0].message and "2030-06-12" in issues[0].message


def test_missing_transport_flagged() -> None:
    issues = find_issues(TRIP, without("train"), NOW)
    assert codes(issues) == [("MISSING_TRANSPORT", ())]
    assert "Porto" in issues[0].message and "Lisbon" in issues[0].message


def test_every_issue_code_is_explained_by_a_rule() -> None:
    emitted = {
        "OVERLAP", "QUOTE_EXPIRED", "UNAVAILABLE", "TRAVELERS_MISMATCH",
        "OUTSIDE_TRIP_PLAN", "MISSING_ACCOMMODATION", "MISSING_TRANSPORT",
    }  # fmt: skip
    assert set(RULES) == emitted
    assert all(len(text) > 20 for text in RULES.values())
