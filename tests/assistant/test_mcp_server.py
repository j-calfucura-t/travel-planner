"""US-12: read-only trip capabilities over MCP, tied to the acting user's permissions.

A short-lived bearer token names the user; every tool authorizes the trip exactly like the REST
routes. A trip id alone grants nothing, and no tool can change anything."""

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.assistant import tokens
from app.config import Settings as AppSettings
from tests.support.app_server import UserClientFactory
from tests.support.bookings import Planned, plan_trip
from tests.support.mcp import call_tool, json_of, list_tools, mcp_url, text_of

pytestmark = pytest.mark.integration

READ_ONLY_TOOLS = {
    "list_my_trips",
    "get_trip",
    "get_itinerary_and_budget",
    "search_options",
    "get_offer",
}
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


@pytest.fixture
def planned(as_user: UserClientFactory, user_ids: dict[str, str], control: httpx.Client) -> Planned:
    """`control` resets the mock first: no fault left over from an earlier test."""
    return plan_trip(as_user, user_ids)


def token_for(settings: AppSettings, user_ids: dict[str, str], handle: str) -> str:
    return tokens.mint(settings, uuid.UUID(user_ids[handle]))


def test_mcp_tools_are_exactly_the_read_only_set(
    app_url: str, app_settings: AppSettings, user_ids: dict[str, str]
) -> None:
    tools = list_tools(app_url, token_for(app_settings, user_ids, "cai"))

    assert {t.name for t in tools} == READ_ONLY_TOOLS
    for tool in tools:
        assert tool.annotations is not None and tool.annotations.read_only_hint is True, tool.name
        assert tool.annotations.destructive_hint is False, tool.name
        assert tool.description, tool.name


def test_viewer_reads_trip_and_itinerary_through_mcp(
    app_url: str,
    app_settings: AppSettings,
    as_user: UserClientFactory,
    user_ids: dict[str, str],
    planned: Planned,
) -> None:
    token = token_for(app_settings, user_ids, "cai")
    rest = as_user("cai")

    trips = json_of(call_tool(app_url, token, "list_my_trips"))
    trip = json_of(call_tool(app_url, token, "get_trip", {"trip_id": planned.trip_id}))
    plan = json_of(
        call_tool(app_url, token, "get_itinerary_and_budget", {"trip_id": planned.trip_id})
    )

    assert [t["id"] for t in trips] == [planned.trip_id]
    assert trip == rest.get(f"/trips/{planned.trip_id}").json()
    assert plan == rest.get(f"/trips/{planned.trip_id}/itinerary").json()


def test_search_through_mcp_matches_rest(
    app_url: str,
    app_settings: AppSettings,
    as_user: UserClientFactory,
    user_ids: dict[str, str],
    planned: Planned,
) -> None:
    token = token_for(app_settings, user_ids, "cai")
    args = {"trip_id": planned.trip_id, "category": "activity", "destination": 0}

    via_mcp = json_of(call_tool(app_url, token, "search_options", args))
    via_rest = (
        as_user("cai")
        .get(f"/trips/{planned.trip_id}/search", params={"category": "activity", "destination": 0})
        .json()
    )

    assert via_mcp["status"] == via_rest["status"] == "complete"
    assert [r["offer_id"] for r in via_mcp["results"]] == [
        r["offer_id"] for r in via_rest["results"]
    ]


def test_get_offer_returns_current_terms(
    app_url: str, app_settings: AppSettings, user_ids: dict[str, str], planned: Planned
) -> None:
    token = token_for(app_settings, user_ids, "cai")

    offer = json_of(
        call_tool(
            app_url, token, "get_offer", {"trip_id": planned.trip_id, "offer_id": "act-lis-tram-p2"}
        )
    )

    assert offer["offer"]["id"] == "act-lis-tram-p2"
    assert offer["offer"]["price"]["currency"] == "USD"
    assert "fetched_at" in offer


def test_nonmember_and_missing_trip_are_identical_via_mcp(
    app_url: str, app_settings: AppSettings, user_ids: dict[str, str], planned: Planned
) -> None:
    outsider = token_for(app_settings, user_ids, "dev")

    foreign = call_tool(app_url, outsider, "get_trip", {"trip_id": planned.trip_id})
    missing = call_tool(app_url, outsider, "get_trip", {"trip_id": str(uuid.uuid4())})

    assert foreign.is_error and missing.is_error
    assert text_of(foreign) == text_of(missing)
    assert text_of(foreign).endswith("Trip not found.")


def test_provider_failure_is_a_tool_error(
    app_url: str,
    app_settings: AppSettings,
    user_ids: dict[str, str],
    planned: Planned,
    control: httpx.Client,
) -> None:
    control.put("/operations/getOffer", json={"mode": "unavailable"}).raise_for_status()
    token = token_for(app_settings, user_ids, "cai")

    result = call_tool(
        app_url, token, "get_offer", {"trip_id": planned.trip_id, "offer_id": "act-lis-tram-p2"}
    )

    assert result.is_error
    assert "unavailable" in text_of(result).lower()


def _initialize(app_url: str, **kwargs: object) -> httpx.Response:
    return httpx.post(mcp_url(app_url), json=INITIALIZE, timeout=10, **kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize("kind", ["missing", "forged", "expired", "other_scope"])
def test_invalid_token_is_401(
    app_url: str, app_settings: AppSettings, user_ids: dict[str, str], kind: str
) -> None:
    uid = uuid.UUID(user_ids["cai"])
    header = {
        "missing": None,
        "forged": tokens.mint(app_settings.model_copy(update={"session_secret": "x"}), uid),
        "expired": tokens.mint(
            app_settings, uid, now=datetime.now(UTC) - timedelta(seconds=10_000)
        ),
        "other_scope": tokens.mint(app_settings, uid, scope="mcp:write"),
    }[kind]
    headers = dict(MCP_HEADERS)
    if header is not None:
        headers["Authorization"] = f"Bearer {header}"

    response = _initialize(app_url, headers=headers)

    assert response.status_code in (401, 403), response.text
    if kind != "other_scope":
        assert response.status_code == 401


def test_session_cookie_is_not_accepted_on_mcp(app_url: str, as_user: UserClientFactory) -> None:
    browser = as_user("cai")  # logged in: carries the session cookie

    response = browser.post(mcp_url(app_url), json=INITIALIZE, headers=MCP_HEADERS)

    assert response.status_code == 401


def test_a_session_cookie_token_is_not_an_mcp_token(
    app_url: str, as_user: UserClientFactory
) -> None:
    """Different salts: the cookie value cannot be replayed as a bearer token."""
    browser = as_user("cai")
    cookie = next(iter(browser.cookies.values()))

    response = _initialize(app_url, headers={**MCP_HEADERS, "Authorization": f"Bearer {cookie}"})

    assert response.status_code == 401
