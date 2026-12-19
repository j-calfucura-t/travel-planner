"""Booking API models. Money is a string with exactly two decimals."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.bookings.transitions import Status
from app.itinerary.schemas import MoneyOut

AMOUNT_PATTERN = r"^(0|[1-9][0-9]{0,9})\.[0-9]{2}$"


class MoneyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: str = Field(pattern=AMOUNT_PATTERN)
    currency: Literal["USD"]


class BookingRequestIn(BaseModel):
    """The terms the user reviewed and confirmed. The provider compares them atomically."""

    model_config = ConfigDict(extra="forbid")
    expected_offer_revision: str = Field(min_length=1, max_length=200)
    expected_price: MoneyIn


class EventOut(BaseModel):
    status: Status
    observation: str
    at: datetime
    http_status: int | None
    provider_request_id: str | None
    detail: str | None


class FailureOut(BaseModel):
    code: str
    message: str


class AttemptOut(BaseModel):
    id: uuid.UUID
    trip_id: uuid.UUID
    item_id: uuid.UUID
    item_title: str
    offer_id: str
    client_reference: str
    status: Status
    meaning: str
    next_steps: list[str]
    active: bool
    expected_revision: str
    expected_price: MoneyOut
    booked_price: MoneyOut  # accepted price once the provider showed it; else the price sent
    provider_booking_id: str | None
    accepted_offer: dict[str, Any] | None  # the provider's immutable snapshot, as received
    failure: FailureOut | None
    requested_by: uuid.UUID
    created_at: datetime
    updated_at: datetime
    events: list[EventOut]


class QuoteOut(BaseModel):
    revision: str
    price: MoneyOut
    valid_until: datetime

    def price_decimal(self) -> Decimal:
        return Decimal(self.price.amount)


class CurrentTermsOut(QuoteOut):
    available: bool
    starts_at: datetime
    ends_at: datetime
    travelers: int


Change = Literal["price", "schedule", "travelers", "availability"]


class ReviewOut(BaseModel):
    item_id: uuid.UUID
    offer_id: str
    quoted: QuoteOut  # what was selected into the itinerary
    current: CurrentTermsOut  # what the provider says now; confirm these to book
    changes: list[Change]
    needs_confirmation: bool
    travelers_match: bool
    bookable: bool
    active_attempt: AttemptOut | None
