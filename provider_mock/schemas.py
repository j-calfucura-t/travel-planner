"""Pydantic models for the public contract (docs/assignment/openAPI.json).

Request models forbid unknown fields and explicit nulls, matching additionalProperties: false
and string-typed optional fields.
"""

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

AMOUNT_PATTERN = r"^(0|[1-9][0-9]*)\.[0-9]{2}$"
Category = Literal["transport", "accommodation", "activity"]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _reject_nulls(cls, data: Any) -> Any:
        if isinstance(data, dict):
            nulls = [k for k, v in data.items() if v is None]
            if nulls:
                raise ValueError(f"null is not allowed for: {', '.join(sorted(nulls))}")
        return data


class Money(ContractModel):
    amount: str = Field(pattern=AMOUNT_PATTERN)
    currency: Literal["USD"]

    def decimal(self) -> Decimal:
        return Decimal(self.amount)


class SearchRequest(ContractModel):
    category: Category
    destination: str = Field(min_length=1, max_length=200)
    origin: str | None = Field(default=None, min_length=1, max_length=200)
    startsOn: date
    endsOn: date
    travelers: int = Field(ge=1, le=20, strict=True)  # reject "2" and 2.0
    providerId: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def _check_rules(self) -> "SearchRequest":
        if self.startsOn > self.endsOn:
            raise ValueError("startsOn must be on or before endsOn")
        if self.category == "transport" and self.origin is None:
            raise ValueError("origin is required for transport searches")
        return self


class CreateBookingRequest(ContractModel):
    clientReference: str = Field(min_length=1, max_length=128)
    offerId: str = Field(min_length=1, max_length=128)
    expectedOfferRevision: str = Field(min_length=1)
    expectedPrice: Money


def format_amount(value: Decimal) -> str:
    """Contract money format: exactly two fractional digits, never exponent notation."""
    return f"{value.quantize(Decimal('0.01')):.2f}"
