"""The contract validation hook must catch real drift, not just pass everything."""

import httpx
import pytest

from tests.support.openapi import assert_matches_contract

OFFER = {
    "id": "offer-hotel-001",
    "providerId": "supplier-a",
    "category": "accommodation",
    "title": "Three-night central hotel stay",
    "description": "One room for two travelers.",
    "destination": "Lisbon",
    "startsAt": "2030-06-10T15:00:00+01:00",
    "endsAt": "2030-06-13T11:00:00+01:00",
    "travelers": 2,
    "price": {"amount": "420.00", "currency": "USD"},
    "revision": "quote-hotel-001-v1",
    "available": True,
    "validUntil": "2030-06-01T12:15:00Z",
}


def _response(status: int, body: object) -> httpx.Response:
    request = httpx.Request("GET", "http://127.0.0.1:9999/v1/offers/offer-hotel-001")
    return httpx.Response(status, json=body, request=request)


def test_contract_validator_accepts_valid_offer() -> None:
    assert_matches_contract(_response(200, OFFER))


@pytest.mark.parametrize(
    "mutation",
    [
        {"price": {"amount": "420", "currency": "USD"}},  # amount must have 2 decimals
        {"origin": None},  # optional field sent as null
        {"unexpected": "field"},  # additionalProperties: false
    ],
)
def test_contract_validator_rejects_invalid_offer(mutation: dict[str, object]) -> None:
    with pytest.raises(Exception):  # noqa: B017 - any openapi-core validation error
        assert_matches_contract(_response(200, {**OFFER, **mutation}))


def test_contract_validator_rejects_error_without_request_id() -> None:
    with pytest.raises(Exception):  # noqa: B017
        assert_matches_contract(_response(404, {"code": "NOT_FOUND", "message": "missing"}))


def test_contract_validator_rejects_undocumented_status() -> None:
    with pytest.raises(Exception):  # noqa: B017
        assert_matches_contract(_response(500, {"detail": "boom"}))
