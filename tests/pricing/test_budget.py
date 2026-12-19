"""US-05: itemized USD costs, estimate vs booked buckets, reproducible rounding (pure)."""

from decimal import Decimal

import pytest

from app.pricing.budget import CostItem, summarize

D = Decimal


def item(item_id: str, estimate: str, state: str = "none", booked: str | None = None) -> CostItem:
    return CostItem(
        item_id=item_id,
        title=item_id,
        estimate=D(estimate),
        quote_expired=False,
        booking_state=state,
        booked_price=D(booked) if booked is not None else None,
    )


def test_empty_itinerary_totals_zero() -> None:
    summary = summarize([], D("1000.00"))
    assert (summary.confirmed, summary.at_risk, summary.estimate, summary.worst_case) == (
        D("0.00"),
        D("0.00"),
        D("0.00"),
        D("0.00"),
    )
    assert summary.remaining_worst_case == D("1000.00")


def test_estimates_sum_exactly_in_decimal() -> None:
    summary = summarize([item("a", "0.10"), item("b", "0.20"), item("c", "33.33")], D("100.00"))
    assert summary.estimate == D("33.63")
    assert str(summary.estimate) == "33.63"


def test_buckets_confirmed_at_risk_estimate() -> None:
    items = [
        item("hotel", "420.00", "confirmed", "420.00"),
        item("flight", "280.00", "pending", "280.00"),
        item("train", "64.50", "unknown", "64.50"),
        item("tour", "50.00"),
    ]
    summary = summarize(items, D("2000.00"))

    assert summary.confirmed == D("420.00")
    assert summary.at_risk == D("344.50")
    assert summary.estimate == D("50.00")
    assert summary.worst_case == D("814.50")
    assert [(line.item_id, line.bucket) for line in summary.lines] == [
        ("hotel", "confirmed"),
        ("flight", "at_risk"),
        ("train", "at_risk"),
        ("tour", "estimate"),
    ]


@pytest.mark.parametrize(
    "state", ["failed", "failed_request", "rejected_changed", "rejected_unavailable"]
)
def test_failed_or_rejected_booking_counts_as_estimate(state: str) -> None:
    """The item is still selected; only its booking failed. It is not money spent."""
    summary = summarize([item("tour", "50.00", state, "50.00")], D("100.00"))
    assert summary.lines[0].bucket == "estimate"
    assert summary.confirmed == summary.at_risk == D("0.00")
    assert summary.estimate == D("50.00")


def test_booked_price_used_not_live_estimate() -> None:
    """After a provider price change, confirmed costs stay at the accepted price."""
    summary = summarize([item("hotel", "999.00", "confirmed", "420.00")], D("1000.00"))
    assert summary.lines[0].amount == D("420.00")
    assert summary.confirmed == D("420.00")


def test_worst_case_and_remaining() -> None:
    items = [item("a", "300.00", "confirmed", "300.00"), item("b", "150.00", "pending", "150.00")]
    summary = summarize(items + [item("c", "100.00")], D("500.00"))

    assert summary.remaining_after_confirmed == D("200.00")
    assert summary.worst_case == D("550.00")
    assert summary.remaining_worst_case == D("-50.00")


def test_over_budget_flags() -> None:
    items = [item("a", "60.00", "confirmed", "60.00"), item("b", "50.00")]
    summary = summarize(items, D("100.00"))
    assert summary.over_budget_confirmed is False
    assert summary.over_budget_worst_case is True


@pytest.mark.parametrize(
    ("budget", "spent", "percent"),
    [
        ("3.00", "1.00", "33.33"),
        ("8.00", "1.00", "12.50"),
        (
            "200.00",
            "0.01",
            "0.01",
        ),  # exactly 0.005 %: half-up gives 0.01 (banker's would give 0.00)
        ("1000.00", "1000.00", "100.00"),
    ],
)
def test_utilization_rounds_half_up(budget: str, spent: str, percent: str) -> None:
    summary = summarize([item("a", spent)], D(budget))
    assert summary.worst_case_percent_of_budget == D(percent)


def test_zero_budget_has_no_percentage() -> None:
    assert summarize([item("a", "10.00")], D("0.00")).worst_case_percent_of_budget is None


@pytest.mark.parametrize("amount", ["10.005", "10.1", "10"])
def test_rejects_amounts_that_are_not_whole_cents(amount: str) -> None:
    with pytest.raises(ValueError, match="cents"):
        summarize([item("a", amount)], D("100.00"))
