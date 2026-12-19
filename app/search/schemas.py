"""Search API models. Results are quotes: they carry no booking status."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

from app.itinerary.schemas import MoneyOut

SearchStatus = Literal["complete", "partial", "empty", "failed"]
NOTICE = (
    "These are current quotes from the provider, not bookings: nothing is booked or held, "
    "and prices and availability can change until you book."
)


class QueryOut(BaseModel):
    category: str
    destination: str
    destination_position: int
    origin: str | None
    starts_on: date
    ends_on: date
    travelers: int


class WarningOut(BaseModel):
    provider_id: str
    code: str
    message: str


FailureCode = Literal["PROVIDER_UNAVAILABLE", "PROVIDER_TIMEOUT", "RATE_LIMITED"]


class FailureOut(BaseModel):
    code: FailureCode
    message: str
    retry_after: int | None = None


class ResultOut(BaseModel):
    offer_id: str
    provider_id: str
    category: str
    title: str
    description: str
    destination: str
    origin: str | None
    starts_at: datetime  # in the offer's own offset
    ends_at: datetime
    travelers: int
    price: MoneyOut  # whole party, whole option
    available: bool
    restrictions: list[str]
    revision: str
    valid_until: datetime
    rank: int
    fits_window: bool
    within_budget: bool
    conflicts: list[str]
    reasons: list[str]


class SearchOut(BaseModel):
    status: SearchStatus
    query: QueryOut
    searched_at: datetime | None  # the provider's search time; none if the search failed
    retrieved_at: datetime  # when this app received the answer (or gave up)
    quotes_valid_until: datetime | None  # earliest validUntil among the results
    warnings: list[WarningOut]
    failure: FailureOut | None
    notice: str = NOTICE
    results: list[ResultOut]
