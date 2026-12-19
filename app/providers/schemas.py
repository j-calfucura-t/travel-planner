"""The contract's Offer, parsed strictly. Anything that does not match is a provider failure."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

AMOUNT_PATTERN = r"^(0|[1-9][0-9]*)\.[0-9]{2}$"


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Money(Contract):
    amount_text: str = Field(alias="amount", pattern=AMOUNT_PATTERN)
    currency: Literal["USD"]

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
    starts_at: AwareDatetime = Field(alias="startsAt")
    ends_at: AwareDatetime = Field(alias="endsAt")
    travelers: Annotated[int, Field(ge=1, le=20, strict=True)]
    price: Money
    revision: Annotated[str, Field(min_length=1)]
    available: Annotated[bool, Field(strict=True)]
    valid_until: AwareDatetime = Field(alias="validUntil")
    restrictions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _ends_after_start(self) -> Self:
        if self.ends_at <= self.starts_at:
            raise ValueError("endsAt must be later than startsAt")
        return self


class OfferResult(BaseModel):
    """The parsed offer plus the exact JSON received, kept as the immutable quote snapshot."""

    offer: Offer
    raw: dict[str, object]
    fetched_at: datetime
