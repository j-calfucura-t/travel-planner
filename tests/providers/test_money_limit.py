"""The provider client's amount limit is exactly what the money columns can store."""

from decimal import Decimal

import pytest
from sqlalchemy import Numeric

from app.bookings.models import BookingAttempt
from app.itinerary.models import ItineraryItem
from app.providers.schemas import MAX_AMOUNT
from app.trips.models import Trip


@pytest.mark.parametrize(
    "column",
    [
        ItineraryItem.__table__.c.price,
        BookingAttempt.__table__.c.expected_price,
        Trip.__table__.c.budget,
    ],
    ids=lambda c: str(c),
)
def test_max_amount_matches_the_money_columns(column: object) -> None:
    kind = column.type  # type: ignore[attr-defined]
    assert isinstance(kind, Numeric)
    largest = Decimal(10) ** (kind.precision - kind.scale) - Decimal(1).scaleb(-kind.scale)
    assert largest == MAX_AMOUNT
