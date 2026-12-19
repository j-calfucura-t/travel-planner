"""GET /offers/{offerId}: current terms, whole-party prices, quote refresh."""

from datetime import datetime

import httpx
import pytest

from tests.provider_mock.helpers import ACTIVITY, HOTEL, current_offer

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    ("offer_id", "amount"),
    [
        (HOTEL, "420.00"),  # 1 room x 3 nights x 140.00
        ("htl-lis-central-p3", "840.00"),  # 2 rooms x 3 nights x 140.00
        (ACTIVITY, "50.00"),  # 2 x 25.00
        ("flt-lon-lis-pm-p3", "346.50"),  # 3 x 115.50
    ],
)
def test_price_covers_whole_party_and_stay(
    provider: httpx.Client, offer_id: str, amount: str
) -> None:
    assert current_offer(provider, offer_id)["price"] == {"amount": amount, "currency": "USD"}


def test_unknown_offer_returns_404(provider: httpx.Client) -> None:
    response = provider.get("/offers/no-such-offer")
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


def test_expired_quote_is_refreshed_with_new_revision_and_future_valid_until(
    provider: httpx.Client, control: httpx.Client
) -> None:
    before = current_offer(provider, HOTEL)
    control.post("/clock/advance", json={"seconds": 901}).raise_for_status()
    now = datetime.fromisoformat(control.get("/clock").json()["now"])

    after = current_offer(provider, HOTEL)

    assert after["revision"] != before["revision"]
    assert datetime.fromisoformat(after["validUntil"]) > now
    assert after["price"] == before["price"]


def test_unexpired_quote_keeps_its_revision(provider: httpx.Client) -> None:
    assert current_offer(provider, HOTEL)["revision"] == current_offer(provider, HOTEL)["revision"]


def test_price_change_bumps_revision(provider: httpx.Client, control: httpx.Client) -> None:
    before = current_offer(provider, HOTEL)
    control.put(f"/offers/{HOTEL}", json={"price": "450.00"}).raise_for_status()

    after = current_offer(provider, HOTEL)

    assert after["price"]["amount"] == "450.00"
    assert after["revision"] != before["revision"]


def test_unavailable_offer_is_returned_with_available_false(
    provider: httpx.Client, control: httpx.Client
) -> None:
    control.put(f"/offers/{HOTEL}", json={"available": False}).raise_for_status()
    assert current_offer(provider, HOTEL)["available"] is False


def test_origin_present_for_transport_and_omitted_otherwise(provider: httpx.Client) -> None:
    assert current_offer(provider, "flt-lon-lis-am-p2")["origin"] == "London"
    assert "origin" not in current_offer(provider, HOTEL)


def test_local_offsets_are_preserved(provider: httpx.Client) -> None:
    hotel = current_offer(provider, HOTEL)
    flight = current_offer(provider, "flt-opo-mad-p1")
    assert hotel["startsAt"] == "2030-06-10T15:00:00+01:00"
    assert flight["startsAt"] == "2030-06-16T10:00:00+01:00"
    assert flight["endsAt"] == "2030-06-16T12:20:00+02:00"
