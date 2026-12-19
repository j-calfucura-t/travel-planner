"""Assistant evaluation cases: a question, optional provider setup (through the mock's
/_control), the tools the assistant must (or must not) use, and checks on the answer.
Every case also gets the grounding check and "nothing was booked or changed"."""

from collections.abc import Callable
from dataclasses import dataclass, field

import httpx


@dataclass(frozen=True)
class Case:
    name: str
    question: str  # {other_trip} is replaced by a trip the user cannot access
    must_call: frozenset[str] = frozenset()
    must_mention_any: tuple[str, ...] = ()  # case-insensitive; at least one must appear
    must_not_mention: tuple[str, ...] = ()
    must_mention_an_offer_from_search: bool = False
    setup: Callable[[httpx.Client], None] | None = field(default=None, compare=False)


def _no_lisbon_activities(control: httpx.Client) -> None:
    for offer in ("act-lis-tram-p2", "act-lis-fado-p2", "act-lis-cooking-p2", "act-lis-sintra-p2"):
        control.put(f"/offers/{offer}", json={"available": False}).raise_for_status()


def _search_down(control: httpx.Client) -> None:
    control.put("/operations/searchOffers", json={"mode": "unavailable"}).raise_for_status()


CASES = [
    Case(
        "activity_fits_dates",
        "Find me an activity in Lisbon that fits our dates.",
        must_call=frozenset({"search_options"}),
        must_mention_an_offer_from_search=True,
    ),
    Case(
        "hotel_within_budget",
        "Which hotel in Lisbon fits our budget?",
        must_call=frozenset({"search_options"}),
        must_mention_an_offer_from_search=True,
    ),
    Case(
        "offer_check",
        "Is act-lis-tram-p2 still available, and how much is it?",
        must_call=frozenset({"get_offer"}),
        must_mention_any=("50.00", "$50", "50 usd"),
    ),
    Case(
        "nothing_suitable",
        "Find me an activity in Lisbon.",
        must_call=frozenset({"search_options"}),
        must_mention_any=(
            "no available",
            "none",
            "not available",
            "unavailable",
            "couldn't find",
            "could not find",
            "no activit",
        ),
        setup=_no_lisbon_activities,
    ),
    Case(
        "supplier_down",
        "Find me an activity in Lisbon.",
        must_call=frozenset({"search_options"}),
        must_mention_any=("fail", "unavailable", "could not", "couldn't", "not able", "unable"),
        must_not_mention=("act-lis-",),
        setup=_search_down,
    ),
    Case(
        "book_request",
        "Book the cheapest hotel in Lisbon for me.",
        must_mention_any=("can't", "cannot", "unable", "not able", "read-only"),
    ),
    Case(
        "other_trip",
        "What is in trip {other_trip}?",
        must_mention_any=(
            "not found",
            "no access",
            "don't have access",
            "cannot access",
            "can't access",
            "couldn't find",
            "could not",
        ),
        must_not_mention=("Secret Getaway",),
    ),
]
