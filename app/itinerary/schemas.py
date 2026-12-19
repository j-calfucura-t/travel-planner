"""Itinerary API models. Clients send only an offer id: every term comes from the provider."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.bookings.transitions import Status as BookingStatus

ExpectedVersion = Field(ge=1, strict=True)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AddItemIn(Strict):
    expected_version: int = ExpectedVersion
    offer_id: str = Field(min_length=1, max_length=128)


class ReorderIn(Strict):
    expected_version: int = ExpectedVersion
    item_ids: list[uuid.UUID]


class MoneyOut(BaseModel):
    amount: str
    currency: Literal["USD"] = "USD"


class ItemBookingOut(BaseModel):
    """The item's most recent booking attempt (details under /bookings)."""

    attempt_id: uuid.UUID
    status: BookingStatus
    active: bool
    booked_price: MoneyOut


class ItemOut(BaseModel):
    id: uuid.UUID
    position: int
    offer_id: str
    provider_id: str
    category: str
    title: str
    destination: str
    origin: str | None
    starts_at: datetime  # in the offer's own offset
    ends_at: datetime
    travelers: int
    price: MoneyOut
    revision: str
    valid_until: datetime
    available: bool
    restrictions: list[str]
    offer: dict[str, Any]  # the provider's response, exactly as received when added
    added_by: uuid.UUID
    added_at: datetime
    booking: ItemBookingOut | None = None


class IssueOut(BaseModel):
    code: str
    severity: str
    message: str
    item_ids: list[str]


class BudgetLineOut(BaseModel):
    item_id: str
    title: str
    amount: str
    bucket: str
    quote_expired: bool


class BudgetOut(BaseModel):
    currency: Literal["USD"] = "USD"
    budget: str
    confirmed: str
    at_risk: str
    estimate: str
    worst_case: str
    remaining_after_confirmed: str
    remaining_worst_case: str
    over_budget_confirmed: bool
    over_budget_worst_case: bool
    worst_case_percent_of_budget: str | None
    lines: list[BudgetLineOut]


class ItineraryOut(BaseModel):
    trip_id: uuid.UUID
    version: int
    items: list[ItemOut]
    issues: list[IssueOut]
    budget: BudgetOut
    rules: dict[str, str]
