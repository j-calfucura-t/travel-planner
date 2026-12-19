"""Budget summary: pure Decimal arithmetic, no IO (US-05).

Rounding rule: every input amount must be whole cents (provider amounts are 2-decimal strings),
so sums are exact. The only derived value, the percentage of budget, is rounded half-up to
2 decimals.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

Bucket = Literal["confirmed", "at_risk", "estimate"]
CENT = Decimal("0.01")
ZERO = Decimal("0.00")

# Booking states (bookings module). Anything else, including no booking, is an estimate.
CONFIRMED_STATES = frozenset({"confirmed"})
AT_RISK_STATES = frozenset({"requesting", "pending", "unknown", "unresolved", "not_accepted"})


@dataclass(frozen=True)
class CostItem:
    item_id: str
    title: str
    estimate: Decimal  # last quoted price of the selected offer
    quote_expired: bool
    booking_state: str = "none"
    booked_price: Decimal | None = None  # accepted price, once a booking was requested


@dataclass(frozen=True)
class CostLine:
    item_id: str
    title: str
    amount: Decimal
    bucket: Bucket
    quote_expired: bool


@dataclass(frozen=True)
class BudgetSummary:
    lines: list[CostLine]
    budget: Decimal
    confirmed: Decimal
    at_risk: Decimal
    estimate: Decimal
    worst_case: Decimal
    remaining_after_confirmed: Decimal
    remaining_worst_case: Decimal
    over_budget_confirmed: bool
    over_budget_worst_case: bool
    worst_case_percent_of_budget: Decimal | None
    currency: str = "USD"


def _cents(value: Decimal, what: str) -> Decimal:
    if value != value.quantize(CENT) or value.as_tuple().exponent != -2:
        raise ValueError(f"{what} must be whole cents with two decimals, got {value}")
    return value


def _line(item: CostItem) -> CostLine:
    bucket: Bucket = "estimate"
    amount = item.estimate
    if item.booked_price is not None and item.booking_state in CONFIRMED_STATES:
        bucket, amount = "confirmed", item.booked_price
    elif item.booked_price is not None and item.booking_state in AT_RISK_STATES:
        bucket, amount = "at_risk", item.booked_price
    return CostLine(
        item_id=item.item_id,
        title=item.title,
        amount=_cents(amount, f"price of {item.item_id}"),
        bucket=bucket,
        quote_expired=item.quote_expired and bucket == "estimate",
    )


def summarize(items: Sequence[CostItem], budget: Decimal) -> BudgetSummary:
    budget = _cents(budget, "budget")
    lines = [_line(item) for item in items]

    def total(bucket: Bucket) -> Decimal:
        return sum((line.amount for line in lines if line.bucket == bucket), ZERO)

    confirmed, at_risk, estimate = total("confirmed"), total("at_risk"), total("estimate")
    worst_case = confirmed + at_risk + estimate
    percent = (worst_case / budget * 100).quantize(CENT, rounding=ROUND_HALF_UP) if budget else None
    return BudgetSummary(
        lines=lines,
        budget=budget,
        confirmed=confirmed,
        at_risk=at_risk,
        estimate=estimate,
        worst_case=worst_case,
        remaining_after_confirmed=budget - confirmed,
        remaining_worst_case=budget - worst_case,
        over_budget_confirmed=confirmed > budget,
        over_budget_worst_case=worst_case > budget,
        worst_case_percent_of_budget=percent,
    )
