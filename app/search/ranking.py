"""Deterministic, explained ranking of search results. Pure: no IO.

Order (each key only breaks ties of the previous ones):
1. available before unavailable
2. fits the destination's dates
3. price within the remaining worst-case budget
4. no schedule conflict with the current itinerary (the itinerary's OVERLAP rule)
5. lower price
6. offer id (so equal options always come out in the same order)
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from app.itinerary.checks import DestinationWindow, ItemFacts, conflicts, fits


@dataclass(frozen=True)
class Candidate:
    offer_id: str
    title: str
    category: str
    destination: str
    starts_at: datetime
    ends_at: datetime
    price: Decimal  # whole-party, whole-option price (contract)
    available: bool


@dataclass(frozen=True)
class RankContext:
    window: DestinationWindow
    remaining_budget: Decimal  # budget minus the current worst case; may be negative
    items: Sequence[ItemFacts]


@dataclass(frozen=True)
class Ranked:
    candidate: Candidate
    rank: int
    fits_window: bool
    within_budget: bool
    conflicts: tuple[str, ...]  # titles of the itinerary items it overlaps
    reasons: tuple[str, ...]


def _reasons(
    c: Candidate, window: DestinationWindow, remaining: Decimal, fit: bool, clash: tuple[str, ...]
) -> tuple[str, ...]:
    dates = f"{window.name} dates ({window.starts_on} to {window.ends_on})"
    reasons = [] if c.available else ["Unavailable at the provider right now."]
    reasons.append(f"Fits {dates}." if fit else f"Outside {dates}.")
    if c.price <= remaining:
        reasons.append(f"Within the remaining budget ({remaining:.2f} USD left).")
    else:
        reasons.append(f"Over the remaining budget by {c.price - remaining:.2f} USD.")
    if clash:
        reasons.append(f"Overlaps {', '.join(clash)}.")
    else:
        reasons.append("No schedule conflict with the current plan.")
    return tuple(reasons)


def rank(candidates: Sequence[Candidate], context: RankContext) -> list[Ranked]:
    scored = []
    for c in candidates:
        fit = fits(context.window, c.destination, c.starts_at, c.ends_at)
        within = c.price <= context.remaining_budget
        clash = tuple(i.title for i in conflicts(c, context.items))
        key = (not c.available, not fit, not within, bool(clash), c.price, c.offer_id)
        reasons = _reasons(c, context.window, context.remaining_budget, fit, clash)
        scored.append((key, c, fit, within, clash, reasons))
    scored.sort(key=lambda s: s[0])
    return [
        Ranked(c, position, fit, within, clash, reasons)
        for position, (_, c, fit, within, clash, reasons) in enumerate(scored, start=1)
    ]
