"""Itinerary checks with deliberately simplified rules, no IO (US-04).

Times are compared as instants (offsets respected); dates are the local calendar dates of
each offer, in its own offset. RULES explains every issue code in plain language.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import combinations
from typing import Literal, Protocol

Severity = Literal["conflict", "warning", "missing"]

RULES: dict[str, str] = {
    "OVERLAP": (
        "Two activities or transports that overlap in time, or two overlapping stays, conflict. "
        "Activities and transport during a stay are fine; touching end and start times are fine."
    ),
    "QUOTE_EXPIRED": (
        "The quoted price is past its validity and is only an estimate now; the current terms "
        "are checked again before booking."
    ),
    "UNAVAILABLE": "The provider reported this option as unavailable when it was last quoted.",
    "TRAVELERS_MISMATCH": (
        "The option was quoted for a different party size than the trip's travelers."
    ),
    "OUTSIDE_TRIP_PLAN": (
        "The option is not in one of the trip's destinations, or falls outside that "
        "destination's dates."
    ),
    "MISSING_ACCOMMODATION": (
        "Every night between a destination's first and last day needs a stay there."
    ),
    "MISSING_TRANSPORT": (
        "Each destination needs transport arriving there (from the trip origin for the first "
        "destination, from the previous destination otherwise)."
    ),
}


@dataclass(frozen=True)
class DestinationWindow:
    name: str
    starts_on: date
    ends_on: date


@dataclass(frozen=True)
class TripFacts:
    travelers: int
    origin: str
    destinations: tuple[DestinationWindow, ...]


@dataclass(frozen=True)
class ItemFacts:
    item_id: str
    category: str
    title: str
    destination: str
    origin: str | None
    starts_at: datetime  # timezone-aware, in the offer's own offset
    ends_at: datetime
    travelers: int
    valid_until: datetime
    available: bool
    booked: bool  # a booking was confirmed or is in flight: the quote no longer matters


@dataclass(frozen=True)
class Issue:
    code: str
    severity: Severity
    message: str
    item_ids: tuple[str, ...] = ()


def _same(a: str, b: str) -> bool:
    return a.strip().casefold() == b.strip().casefold()


class Timed(Protocol):
    """Anything with a category and a time span: an itinerary item or a search candidate."""

    @property
    def category(self) -> str: ...
    @property
    def starts_at(self) -> datetime: ...
    @property
    def ends_at(self) -> datetime: ...


def overlaps(a: Timed, b: Timed) -> bool:
    """The OVERLAP rule: two stays, or two non-stays, whose times overlap (touching is fine).
    A stay may overlap activities and transport."""
    if (a.category == "accommodation") != (b.category == "accommodation"):
        return False
    return a.starts_at < b.ends_at and b.starts_at < a.ends_at


def conflicts[T: Timed](candidate: Timed, items: Sequence[T]) -> list[T]:
    """The items `candidate` would conflict with, by the same rule as the itinerary checks."""
    return [item for item in items if overlaps(candidate, item)]


def fits(
    window: DestinationWindow, destination: str, starts_at: datetime, ends_at: datetime
) -> bool:
    """In the window's destination, with local dates inside the window."""
    return (
        _same(window.name, destination)
        and window.starts_on <= starts_at.date()
        and ends_at.date() <= window.ends_on
    )


def _overlaps(trip: TripFacts, items: Sequence[ItemFacts]) -> list[Issue]:
    return [
        Issue("OVERLAP", "conflict", f"{a.title} and {b.title} overlap.", (a.item_id, b.item_id))
        for a, b in combinations(items, 2)
        if overlaps(a, b)
    ]


def _per_item(trip: TripFacts, items: Sequence[ItemFacts], now: datetime) -> list[Issue]:
    issues = []
    for item in items:
        if not item.booked and now >= item.valid_until:
            issues.append(
                Issue(
                    "QUOTE_EXPIRED",
                    "warning",
                    f"The price of {item.title} is an expired estimate.",
                    (item.item_id,),
                )
            )
        if not item.booked and not item.available:
            issues.append(
                Issue(
                    "UNAVAILABLE",
                    "warning",
                    f"{item.title} was reported unavailable.",
                    (item.item_id,),
                )
            )
        if item.travelers != trip.travelers:
            issues.append(
                Issue(
                    "TRAVELERS_MISMATCH",
                    "conflict",
                    f"{item.title} is for {item.travelers} travelers; "
                    f"the trip has {trip.travelers}.",
                    (item.item_id,),
                )
            )
        if not any(
            fits(d, item.destination, item.starts_at, item.ends_at) for d in trip.destinations
        ):
            issues.append(
                Issue(
                    "OUTSIDE_TRIP_PLAN",
                    "warning",
                    f"{item.title} ({item.destination}) is outside the trip's "
                    "destinations or dates.",
                    (item.item_id,),
                )
            )
    return issues


def _missing(trip: TripFacts, items: Sequence[ItemFacts]) -> list[Issue]:
    issues = []
    for index, dest in enumerate(trip.destinations):
        nights = {
            dest.starts_on + timedelta(days=n) for n in range((dest.ends_on - dest.starts_on).days)
        }
        for stay in items:
            if stay.category == "accommodation" and _same(stay.destination, dest.name):
                night, last = stay.starts_at.date(), stay.ends_at.date()
                while night < last:
                    nights.discard(night)
                    night += timedelta(days=1)
        if nights:
            listed = ", ".join(n.isoformat() for n in sorted(nights))
            issues.append(
                Issue(
                    "MISSING_ACCOMMODATION",
                    "missing",
                    f"No stay in {dest.name} for the nights of {listed}.",
                )
            )
        arrives = any(i.category == "transport" and _same(i.destination, dest.name) for i in items)
        if not arrives:
            source = trip.origin if index == 0 else trip.destinations[index - 1].name
            issues.append(
                Issue(
                    "MISSING_TRANSPORT", "missing", f"No transport to {dest.name} (from {source})."
                )
            )
    return issues


def find_issues(trip: TripFacts, items: Sequence[ItemFacts], now: datetime) -> list[Issue]:
    """Issues in a stable order: conflicts between items, per-item problems, missing parts."""
    return [*_overlaps(trip, items), *_per_item(trip, items, now), *_missing(trip, items)]
