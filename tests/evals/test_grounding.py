"""The grounding checker itself (deterministic; no model, no network)."""

from decimal import Decimal

from tests.evals.grounding import amounts, offer_ids, ungrounded

TOOL = '{"results":[{"offer_id":"act-lis-tram-p2","price":{"amount":"50.00","currency":"USD"}}]}'


def test_grounded_answer_passes() -> None:
    answer = "The Historic tram tour (act-lis-tram-p2) costs $50.00, or 50 USD."
    assert ungrounded(answer, [TOOL]) == []


def test_invented_price_is_flagged() -> None:
    assert ungrounded("act-lis-tram-p2 costs $45.00", [TOOL]) == [
        "amount 45.00 not in any tool result"
    ]


def test_invented_offer_is_flagged() -> None:
    assert ungrounded("Try act-lis-sintra-p2.", [TOOL]) == [
        "offer id act-lis-sintra-p2 not in any tool result"
    ]


def test_money_formats_are_recognized() -> None:
    assert amounts("$1,234.50, 99 USD, USD 12.5 and 7 dollars") == {
        Decimal("1234.50"),
        Decimal("99"),
        Decimal("12.5"),
        Decimal("7"),
    }


def test_dates_and_counts_are_not_money() -> None:
    assert amounts("From 2030-06-10 for 2 travelers, 3 nights") == set()
    assert offer_ids("act-lis-tram-p2, htl-opo-river-p2.") == {
        "act-lis-tram-p2",
        "htl-opo-river-p2",
    }
