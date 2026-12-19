"""Authentication and contract-shaped errors ({code, message, requestId})."""

import httpx
import pytest
from fastapi.testclient import TestClient

from provider_mock.config import Settings
from provider_mock.main import create_app
from tests.provider_mock.helpers import HOTEL, booking_body, current_offer, new_key
from tests.support.openapi import contract_hook

pytestmark = pytest.mark.integration


def _anonymous(mock_url: str) -> httpx.Client:
    return httpx.Client(base_url=f"{mock_url}/v1", event_hooks={"response": [contract_hook]})


@pytest.mark.parametrize("authorization", [None, "Bearer wrong-token", "Basic dXNlcjpwYXNz"])
def test_missing_or_invalid_token_returns_401(
    mock_url: str, control: httpx.Client, authorization: str | None
) -> None:
    headers = {"Authorization": authorization} if authorization else {}
    with _anonymous(mock_url) as client:
        response = client.get(f"/offers/{HOTEL}", headers=headers)
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHORIZED"


@pytest.mark.parametrize(
    "change",
    [
        {"unexpected": "field"},
        {"expectedPrice": {"amount": "420", "currency": "USD"}},
        {"expectedPrice": {"amount": 420.0, "currency": "USD"}},  # number, not string
        {"expectedPrice": {"amount": "420.00", "currency": "EUR"}},
        {"expectedPrice": {"amount": "-1.00", "currency": "USD"}},
        {"clientReference": None},
        {"clientReference": ""},
        {"clientReference": "x" * 129},
    ],
)
def test_invalid_booking_body_returns_400_bad_request(
    provider: httpx.Client, change: dict[str, object]
) -> None:
    body = {**booking_body(current_offer(provider, HOTEL)), **change}

    response = provider.post("/bookings", json=body, headers={"Idempotency-Key": new_key()})

    assert response.status_code == 400, response.text
    assert response.json()["code"] == "BAD_REQUEST"


def test_malformed_json_returns_400(provider: httpx.Client) -> None:
    response = provider.post(
        "/bookings",
        content=b"{not json",
        headers={"Idempotency-Key": new_key(), "Content-Type": "application/json"},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "BAD_REQUEST"


@pytest.mark.parametrize("key", [None, "", "k" * 129])
def test_missing_or_invalid_idempotency_key_returns_400(
    provider: httpx.Client, key: str | None
) -> None:
    headers = {} if key is None else {"Idempotency-Key": key}
    response = provider.post(
        "/bookings", json=booking_body(current_offer(provider, HOTEL)), headers=headers
    )
    assert response.status_code == 400
    assert response.json()["code"] == "BAD_REQUEST"


@pytest.mark.parametrize("path", ["/offers/", "/bookings/", "/bookings/by-reference/"])
def test_overlong_identifier_returns_404(provider: httpx.Client, path: str) -> None:
    """GET operations list no 400 response, so an impossible id is simply not visible."""
    response = provider.get(path + "x" * 129)
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


def test_unknown_route_returns_contract_error_shape(provider: httpx.Client) -> None:
    response = provider.get("/no-such-route")
    body = response.json()
    assert response.status_code == 404
    assert set(body) == {"code", "message", "requestId"}
    assert body["code"] == "NOT_FOUND"


def test_error_request_id_matches_header(provider: httpx.Client) -> None:
    response = provider.get("/offers/no-such-offer")
    assert response.json()["requestId"] == response.headers["X-Request-Id"]


def test_control_requires_token(mock_url: str, control: httpx.Client) -> None:
    response = httpx.post(f"{mock_url}/_control/reset")
    assert response.status_code == 401


def test_control_is_not_mounted_when_disabled(mock_settings: Settings) -> None:
    app = create_app(mock_settings.model_copy(update={"control_enabled": False}))
    client = TestClient(app)  # no lifespan: no database needed for routing
    response = client.post("/_control/reset", headers={"X-Control-Token": "test-control-token"})
    assert response.status_code == 404


def test_trailing_slash_is_not_redirected(provider: httpx.Client) -> None:
    """307 is not a contract status; a redirect-following client would re-POST."""
    response = provider.post("/bookings/", json={}, headers={"Idempotency-Key": new_key()})
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


def test_method_not_allowed_keeps_allow_header_and_error_shape(provider: httpx.Client) -> None:
    response = provider.delete("/bookings")
    assert response.status_code == 405
    assert set(response.json()) == {"code", "message", "requestId"}
    assert "POST" in response.headers["Allow"]


def test_unexpected_error_returns_contract_error_shape(mock_settings: Settings) -> None:
    """Status stays 500; the body is contract-shaped.

    The handler must not turn this into 503, whose contract meaning is 'no booking created'.
    """
    app = create_app(mock_settings)

    @app.get("/v1/_boom")
    def boom() -> None:
        raise RuntimeError("simulated bug")

    client = TestClient(app, raise_server_exceptions=False)  # no lifespan: no database needed
    response = client.get("/v1/_boom")

    assert response.status_code == 500
    assert set(response.json()) == {"code", "message", "requestId"}
    assert response.json()["requestId"] == response.headers["X-Request-Id"]
