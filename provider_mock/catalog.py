"""Fixture catalog: suppliers and dated offers, expanded into one offer row per party size.

GET /offers/{offerId} has no travelers parameter, so an offer id identifies the party size:
`{fixture_id}-p{travelers}`. The price covers the whole party and the whole segment/stay.
"""

import json
import math
from datetime import datetime, timedelta
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any

from provider_mock.models import OfferRow

CATALOG_PATH = Path(__file__).parent / "fixtures" / "catalog.json"


@cache
def _catalog() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(CATALOG_PATH.read_text())
    return data


def suppliers() -> dict[str, list[str]]:
    result: dict[str, list[str]] = _catalog()["suppliers"]
    return result


def _offset_minutes(dt: datetime) -> int:
    offset = dt.utcoffset()
    assert offset is not None, "fixture datetimes must carry an offset"
    return int(offset / timedelta(minutes=1))


def price_for(fixture: dict[str, Any], travelers: int) -> Decimal:
    pricing = fixture["pricing"]
    amount = Decimal(pricing["amount"])
    if pricing["type"] == "per_traveler":
        total = amount * travelers
    elif pricing["type"] == "per_room_night":
        starts = datetime.fromisoformat(fixture["startsAt"])
        ends = datetime.fromisoformat(fixture["endsAt"])
        nights = (ends.date() - starts.date()).days  # local calendar nights
        rooms = math.ceil(travelers / pricing["roomCapacity"])
        total = amount * rooms * nights
    else:
        raise ValueError(f"unknown pricing type {pricing['type']}")
    return total.quantize(Decimal("0.01"))


def build_offer_rows(now: datetime, validity_seconds: int) -> list[OfferRow]:
    rows: list[OfferRow] = []
    for fx in _catalog()["fixtures"]:
        starts = datetime.fromisoformat(fx["startsAt"])
        ends = datetime.fromisoformat(fx["endsAt"])
        outcome = fx.get("outcome", {"status": "confirmed"})
        for travelers in range(1, fx["maxTravelers"] + 1):
            label = "traveler" if travelers == 1 else "travelers"
            rows.append(
                OfferRow(
                    id=f"{fx['id']}-p{travelers}",
                    fixture_id=fx["id"],
                    provider_id=fx["providerId"],
                    category=fx["category"],
                    travelers=travelers,
                    title=fx["title"],
                    description=f"{fx['description']} For {travelers} {label}.",
                    destination=fx["destination"],
                    origin=fx.get("origin"),
                    starts_at=starts,
                    starts_offset_minutes=_offset_minutes(starts),
                    ends_at=ends,
                    ends_offset_minutes=_offset_minutes(ends),
                    price=price_for(fx, travelers),
                    revision_no=1,
                    available=fx["inventory"] > 0,
                    inventory=fx["inventory"],
                    valid_until=now + timedelta(seconds=validity_seconds),
                    restrictions=list(fx.get("restrictions", [])),
                    outcome_status=outcome["status"],
                    outcome_resolves_to=outcome.get("resolvesTo"),
                    outcome_pending_seconds=outcome.get("pendingSeconds", 0),
                    outcome_failure_code=outcome.get("failureCode"),
                    outcome_failure_message=outcome.get("failureMessage"),
                )
            )
    return rows
