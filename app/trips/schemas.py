"""Trip API models. Money is a string with exactly two decimals; never a JSON number."""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.auth.schemas import UserOut

BUDGET_PATTERN = r"^(0|[1-9][0-9]{0,9})\.[0-9]{2}$"
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Budget = Annotated[str, Field(pattern=BUDGET_PATTERN, examples=["2500.00"])]
Travelers = Annotated[int, Field(ge=1, le=20, strict=True)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DestinationIn(Strict):
    name: Name
    starts_on: date
    ends_on: date

    @model_validator(mode="after")
    def _dates(self) -> Self:
        if self.ends_on < self.starts_on:
            raise ValueError("The end date must be on or after the start date.")
        return self


def _check_destination_order(destinations: list[DestinationIn]) -> list[DestinationIn]:
    for previous, current in zip(destinations, destinations[1:], strict=False):
        if current.starts_on < previous.ends_on:
            raise ValueError(
                f"{current.name} starts before {previous.name} ends; destinations must be in "
                "order and may share only the travel day"
            )
    return destinations


# Field-level so validation errors point at `destinations`.
Destinations = Annotated[
    list[DestinationIn],
    Field(min_length=1, max_length=10),
    AfterValidator(_check_destination_order),
]


class TripCreate(Strict):
    name: Name
    origin: Name
    travelers: Travelers
    budget: Budget
    destinations: Destinations


class TripUpdate(Strict):
    expected_version: int = Field(ge=1)
    name: Name | None = None
    origin: Name | None = None
    travelers: Travelers | None = None
    budget: Budget | None = None
    destinations: Destinations | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not self.model_fields_set - {"expected_version"}:
            raise ValueError("nothing to update")
        return self


class DestinationOut(BaseModel):
    position: int
    name: str
    starts_on: date
    ends_on: date


class MemberOut(BaseModel):
    user: UserOut
    role: str


class TripOut(BaseModel):
    id: uuid.UUID
    name: str
    origin: str
    travelers: int
    budget: str
    currency: Literal["USD"] = "USD"
    starts_on: date
    ends_on: date
    destinations: list[DestinationOut]
    members: list[MemberOut]
    my_role: str
    version: int
    created_at: datetime
    updated_at: datetime


class TripSummaryOut(BaseModel):
    id: uuid.UUID
    name: str
    starts_on: date
    ends_on: date
    my_role: str
    version: int


class MemberRoleIn(Strict):
    role: Literal["editor", "viewer"]
