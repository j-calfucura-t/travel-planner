"""The contract's Offer, parsed strictly. Anything that does not match is a provider failure."""

import re
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

AMOUNT_PATTERN = r"^(0|[1-9][0-9]*)\.[0-9]{2}$"
# The contract allows any size; money is stored as NUMERIC(12,2) (ADR 0018). A larger amount
# is refused here like any other unusable value, so it never reaches the database.
MAX_AMOUNT = Decimal("9999999999.99")
# RFC 3339 date-time (the contract's `format: date-time`): 'T' separator, mandatory offset.
RFC3339 = re.compile(r"^\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(\.\d+)?([Zz]|[+-]\d{2}:\d{2})$")


def _rfc3339(value: object) -> datetime:
    if not isinstance(value, str) or not RFC3339.match(value):
        raise ValueError("must be an RFC 3339 date-time string with an offset")
    return datetime.fromisoformat(value.upper())


DateTime = Annotated[datetime, BeforeValidator(_rfc3339)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Money(Contract):
    amount_text: str = Field(alias="amount", pattern=AMOUNT_PATTERN)
    currency: Literal["USD"]

    @model_validator(mode="after")
    def _storable(self) -> Self:
        if Decimal(self.amount_text) > MAX_AMOUNT:
            raise ValueError(f"amount is larger than {MAX_AMOUNT}, the most this app can store")
        return self

    @property
    def amount(self) -> Decimal:
        return Decimal(self.amount_text)


class Offer(Contract):
    id: Annotated[str, Field(min_length=1, max_length=128)]
    provider_id: Annotated[str, Field(alias="providerId", min_length=1, max_length=128)]
    category: Literal["transport", "accommodation", "activity"]
    title: Annotated[str, Field(min_length=1)]
    description: Annotated[str, Field(min_length=1)]
    destination: Annotated[str, Field(min_length=1)]
    origin: Annotated[str, Field(min_length=1)] | None = None
    starts_at: DateTime = Field(alias="startsAt")
    ends_at: DateTime = Field(alias="endsAt")
    travelers: Annotated[int, Field(ge=1, le=20, strict=True)]
    price: Money
    revision: Annotated[str, Field(min_length=1)]
    available: Annotated[bool, Field(strict=True)]
    valid_until: DateTime = Field(alias="validUntil")
    restrictions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _ends_after_start(self) -> Self:
        if self.ends_at <= self.starts_at:
            raise ValueError("endsAt must be later than startsAt")
        return self


class BookingFailure(Contract):
    code: Annotated[str, Field(min_length=1)]
    message: Annotated[str, Field(min_length=1)]


class Booking(Contract):
    id: Annotated[str, Field(min_length=1, max_length=128)]
    client_reference: Annotated[str, Field(alias="clientReference", min_length=1, max_length=128)]
    offer: Offer
    status: Literal["pending", "confirmed", "failed"]
    created_at: DateTime = Field(alias="createdAt")
    updated_at: DateTime = Field(alias="updatedAt")
    failure: BookingFailure | None = None

    @model_validator(mode="after")
    def _failure_only_when_failed(self) -> Self:
        if (self.status == "failed") != (self.failure is not None):
            raise ValueError("a failed booking includes failure; pending and confirmed omit it")
        if self.updated_at < self.created_at:
            raise ValueError("updatedAt must not be before createdAt")
        return self


class BookingResult(BaseModel):
    """A parsed booking plus the exact JSON received."""

    booking: Booking
    raw: dict[str, object]


class SupplierWarning(Contract):
    provider_id: Annotated[str, Field(alias="providerId", min_length=1)]
    code: Literal["PROVIDER_UNAVAILABLE", "PROVIDER_TIMEOUT", "RATE_LIMITED"]
    message: Annotated[str, Field(min_length=1)]


class SearchResult(Contract):
    """The contract's SearchResponse. partial is true exactly when some supplier failed (and
    one warning per failed supplier is present); a complete search has no warnings."""

    offers: list[Offer]
    partial: Annotated[bool, Field(strict=True)]
    warnings: list[SupplierWarning]
    searched_at: DateTime = Field(alias="searchedAt")

    @model_validator(mode="after")
    def _partial_matches_warnings(self) -> Self:
        if self.partial != bool(self.warnings):
            raise ValueError("partial must be true exactly when warnings are present")
        return self


class Error(BaseModel):
    """The contract's Error body. Parsed leniently: it is used for diagnostics and to tell a
    provider 404 from someone else's 404."""

    code: str
    message: str = ""
    request_id: str | None = Field(default=None, alias="requestId")


class OfferResult(BaseModel):
    """The parsed offer plus the exact JSON received, kept as the immutable quote snapshot."""

    offer: Offer
    raw: dict[str, object]
    fetched_at: datetime
