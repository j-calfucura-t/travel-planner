"""Search ranking is a deterministic pure function, and every position is explained."""

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

from app.itinerary.checks import DestinationWindow, ItemFacts, conflicts
from app.search.ranking import Candidate, RankContext, rank

LISBON = DestinationWindow("Lisbon", date(2030, 6, 10), date(2030, 6, 13))
TZ = timezone(timedelta(hours=1))


def at(day: int, hour: int) -> datetime:
    return datetime(2030, 6, day, hour, tzinfo=TZ)


def candidate(offer_id: str, price: str, **overrides: object) -> Candidate:
    fields: dict[str, object] = {
        "offer_id": offer_id,
        "title": offer_id,
        "category": "activity",
        "destination": "Lisbon",
        "starts_at": at(11, 10),
        "ends_at": at(11, 12),
        "price": Decimal(price),
        "available": True,
    }
    fields.update(overrides)
    return Candidate(**fields)  # type: ignore[arg-type]


def item(title: str, start: datetime, end: datetime, category: str = "activity") -> ItemFacts:
    return ItemFacts(
        item_id=title,
        category=category,
        title=title,
        destination="Lisbon",
        origin=None,
        starts_at=start,
        ends_at=end,
        travelers=2,
        valid_until=datetime(2031, 1, 1, tzinfo=UTC),
        available=True,
        booked=False,
    )


def context(remaining: str = "1000.00", items: tuple[ItemFacts, ...] = ()) -> RankContext:
    return RankContext(window=LISBON, remaining_budget=Decimal(remaining), items=items)


def order(ranked: list) -> list[str]:  # type: ignore[type-arg]
    return [r.candidate.offer_id for r in ranked]


def test_rank_order_fit_budget_conflict_price() -> None:
    tram = item("Tram tour", at(11, 10), at(11, 12))
    candidates = [
        candidate("cheap-outside", "10.00", starts_at=at(14, 10), ends_at=at(14, 12)),
        candidate("over-budget", "900.00", starts_at=at(12, 10), ends_at=at(12, 12)),
        candidate("conflicting", "20.00"),  # overlaps the tram
        candidate("fits-expensive", "80.00", starts_at=at(12, 14), ends_at=at(12, 16)),
        candidate("fits-cheap", "30.00", starts_at=at(12, 18), ends_at=at(12, 20)),
    ]

    ranked = rank(candidates, context(remaining="500.00", items=(tram,)))

    assert order(ranked) == [
        "fits-cheap",
        "fits-expensive",
        "conflicting",
        "over-budget",
        "cheap-outside",
    ]
    assert [r.rank for r in ranked] == [1, 2, 3, 4, 5]


def test_unavailable_offers_rank_last() -> None:
    ranked = rank([candidate("gone", "1.00", available=False), candidate("ok", "99.00")], context())
    assert order(ranked) == ["ok", "gone"]
    assert "Unavailable" in ranked[1].reasons[0]


def test_ties_break_by_offer_id() -> None:
    same = [candidate(i, "25.00", starts_at=at(12, 10), ends_at=at(12, 12)) for i in "cab"]
    assert order(rank(same, context())) == ["a", "b", "c"]
    assert order(rank(list(reversed(same)), context())) == ["a", "b", "c"]


def test_reasons_explain_each_result() -> None:
    tram = item("Tram tour", at(11, 10), at(11, 12))
    [conflicting] = rank([candidate("fado", "45.00")], context(items=(tram,)))
    [fine] = rank(
        [candidate("sintra", "80.00", starts_at=at(12, 9), ends_at=at(12, 17))],
        context(items=(tram,)),
    )

    assert conflicting.conflicts == ("Tram tour",)
    assert any("Overlaps Tram tour" in r for r in conflicting.reasons)
    assert fine.fits_window and fine.within_budget and not fine.conflicts
    assert any("Fits Lisbon dates" in r for r in fine.reasons)
    assert any("No schedule conflict" in r for r in fine.reasons)


def test_over_budget_reason_states_amount() -> None:
    [ranked] = rank([candidate("pricey", "620.00")], context(remaining="500.00"))
    assert not ranked.within_budget
    assert any("Over the remaining budget by 120.00 USD" in r for r in ranked.reasons)


def test_already_over_budget_trip_reports_every_option_over() -> None:
    [ranked] = rank([candidate("any", "1.00")], context(remaining="-50.00"))
    assert not ranked.within_budget
    assert any("by 51.00 USD" in r for r in ranked.reasons)


def test_conflict_uses_itinerary_overlap_rule() -> None:
    hotel = item("Hotel", at(10, 15), at(13, 11), category="accommodation")
    tram = item("Tram tour", at(11, 10), at(11, 12))
    touching = candidate("touching", "1.00", starts_at=at(11, 12), ends_at=at(11, 14))

    assert conflicts(candidate("during-stay", "1.00"), [hotel]) == []  # stays may overlap
    assert conflicts(touching, [tram]) == []  # touching end/start times are fine
    assert conflicts(candidate("same-time", "1.00"), [tram]) == [tram]
    second_stay = candidate(
        "other-hotel", "1.00", category="accommodation", starts_at=at(12, 15), ends_at=at(14, 11)
    )
    assert conflicts(second_stay, [hotel]) == [hotel]
