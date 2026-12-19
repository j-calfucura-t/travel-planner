"""Every trip-scoped route: declared role, enforced role, and no existence leak to outsiders.

EXPECTED is the single source of truth. A new {trip_id} route fails
test_every_trip_route_declares_a_role until it is added here with its minimum role.
"""

import dataclasses
import importlib
import json
import pkgutil
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import APIRouter
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

import app
from app.assistant import tokens as mcp_tokens
from app.config import Settings as AppSettings
from app.db import make_engine, make_session_factory
from app.main import create_app
from app.worker import run_document_sweep
from tests.support.app_server import APP_TEST_DATABASE_URL, UserClientFactory
from tests.support.bookings import TRAM, add_item, book_reviewed, plan_trip, review
from tests.support.mcp import call_tool as mcp_call_tool
from tests.support.mcp import list_tools as mcp_list_tools
from tests.support.mcp import text_of as mcp_text_of
from tests.support.sse import EventStream

pytestmark = pytest.mark.integration

RANK = {"viewer": 1, "editor": 2, "organizer": 3}
ROLE_OF = {"ana": "organizer", "ben": "editor", "cai": "viewer"}  # dev is an outsider
SUCCESS = {"GET": 200, "POST": 201, "PATCH": 200, "PUT": 200, "DELETE": 200}


@dataclass(frozen=True)
class Ctx:
    trip_id: str
    version: int
    item_id: str  # selected, not booked
    item_revision: str
    booked_item_id: str  # selected and booked
    attempt_id: str
    document_id: str
    user_ids: dict[str, str]


@dataclass(frozen=True)
class Call:
    role: str
    success: int
    build: Callable[[Ctx], dict[str, Any]]  # httpx request kwargs: url plus json/params
    stream: bool = False  # an SSE route: check the status and first event, then hang up


EXPECTED: dict[tuple[str, str], Call] = {
    ("GET", "/api/trips/{trip_id}"): Call("viewer", 200, lambda c: {"url": f"/trips/{c.trip_id}"}),
    ("PATCH", "/api/trips/{trip_id}"): Call(
        "organizer",
        200,
        lambda c: {
            "url": f"/trips/{c.trip_id}",
            "json": {"expected_version": c.version, "name": "Renamed"},
        },
    ),
    ("PUT", "/api/trips/{trip_id}/members/{user_id}"): Call(
        "organizer",
        200,
        lambda c: {
            "url": f"/trips/{c.trip_id}/members/{c.user_ids['dev']}",
            "json": {"role": "viewer"},
        },
    ),
    ("DELETE", "/api/trips/{trip_id}/members/{user_id}"): Call(
        "organizer", 204, lambda c: {"url": f"/trips/{c.trip_id}/members/{c.user_ids['cai']}"}
    ),
    ("GET", "/api/trips/{trip_id}/itinerary"): Call(
        "viewer", 200, lambda c: {"url": f"/trips/{c.trip_id}/itinerary"}
    ),
    ("POST", "/api/trips/{trip_id}/itinerary/items"): Call(
        "editor",
        201,
        lambda c: {
            "url": f"/trips/{c.trip_id}/itinerary/items",
            "json": {"expected_version": c.version, "offer_id": "act-lis-tram-p2"},
        },
    ),
    ("DELETE", "/api/trips/{trip_id}/itinerary/items/{item_id}"): Call(
        "editor",
        200,
        lambda c: {
            "url": f"/trips/{c.trip_id}/itinerary/items/{c.item_id}",
            "params": {"expected_version": c.version},
        },
    ),
    ("PUT", "/api/trips/{trip_id}/itinerary/order"): Call(
        "editor",
        200,
        lambda c: {
            "url": f"/trips/{c.trip_id}/itinerary/order",
            "json": {"expected_version": c.version, "item_ids": [c.booked_item_id, c.item_id]},
        },
    ),
    ("GET", "/api/trips/{trip_id}/itinerary/items/{item_id}/booking-review"): Call(
        "editor",
        200,
        lambda c: {"url": f"/trips/{c.trip_id}/itinerary/items/{c.item_id}/booking-review"},
    ),
    ("POST", "/api/trips/{trip_id}/itinerary/items/{item_id}/bookings"): Call(
        "editor",
        201,
        lambda c: {
            "url": f"/trips/{c.trip_id}/itinerary/items/{c.item_id}/bookings",
            "json": {
                "expected_offer_revision": c.item_revision,
                "expected_price": {"amount": "420.00", "currency": "USD"},
            },
        },
    ),
    ("GET", "/api/trips/{trip_id}/bookings"): Call(
        "viewer", 200, lambda c: {"url": f"/trips/{c.trip_id}/bookings"}
    ),
    ("GET", "/api/trips/{trip_id}/bookings/{attempt_id}"): Call(
        "viewer", 200, lambda c: {"url": f"/trips/{c.trip_id}/bookings/{c.attempt_id}"}
    ),
    ("POST", "/api/trips/{trip_id}/bookings/{attempt_id}/check"): Call(
        "editor", 200, lambda c: {"url": f"/trips/{c.trip_id}/bookings/{c.attempt_id}/check"}
    ),
    ("GET", "/api/trips/{trip_id}/search"): Call(
        "viewer",
        200,
        lambda c: {
            "url": f"/trips/{c.trip_id}/search",
            "params": {"category": "accommodation", "destination": 0},
        },
    ),
    # ctx already requested a document for this exact state, so a new request returns it (200).
    ("POST", "/api/trips/{trip_id}/documents"): Call(
        "editor", 200, lambda c: {"url": f"/trips/{c.trip_id}/documents"}
    ),
    ("GET", "/api/trips/{trip_id}/documents"): Call(
        "viewer", 200, lambda c: {"url": f"/trips/{c.trip_id}/documents"}
    ),
    ("GET", "/api/trips/{trip_id}/documents/{document_id}"): Call(
        "viewer", 200, lambda c: {"url": f"/trips/{c.trip_id}/documents/{c.document_id}"}
    ),
    ("POST", "/api/trips/{trip_id}/assistant"): Call(
        "viewer",
        200,
        lambda c: {
            "url": f"/trips/{c.trip_id}/assistant",
            "json": {"messages": [{"role": "user", "content": "What is in my itinerary?"}]},
        },
    ),
    ("GET", "/api/trips/{trip_id}/events"): Call(
        "viewer", 200, lambda c: {"url": f"/trips/{c.trip_id}/events"}, stream=True
    ),
    ("GET", "/api/trips/{trip_id}/documents/{document_id}/file"): Call(
        "viewer", 200, lambda c: {"url": f"/trips/{c.trip_id}/documents/{c.document_id}/file"}
    ),
}
ROUTES = sorted(EXPECTED)


def _send(client: httpx.Client, method: str, call: Call, ctx: Ctx) -> httpx.Response:
    if not call.stream:
        return client.request(method, **call.build(ctx))
    with EventStream(client, call.build(ctx)["url"]) as events:
        if events.response.status_code == 200:
            assert events.next()["event"] == "ready"
        return events.response


def _declared_roles(dependant: Dependant) -> list[str]:
    found: list[str] = []
    for dep in dependant.dependencies:
        role = getattr(dep.call, "min_role", None)
        if role is not None:
            found.append(role)
        found.extend(_declared_roles(dep))
    return found


def _api_routes() -> dict[tuple[str, str], APIRoute]:
    """Every APIRoute defined in an app.<module>.api router (public FastAPI objects only)."""
    routes: dict[tuple[str, str], APIRoute] = {}
    for info in pkgutil.walk_packages(app.__path__, "app."):
        if not info.name.endswith(".api"):
            continue
        module = importlib.import_module(info.name)
        for value in vars(module).values():
            if isinstance(value, APIRouter):
                for route in value.routes:
                    if isinstance(route, APIRoute):
                        routes.update({(m, route.path): route for m in route.methods})
    return routes


def test_every_trip_route_declares_a_role(app_settings: AppSettings) -> None:
    mounted = {
        (method.upper(), path)
        for path, operations in create_app(app_settings).openapi()["paths"].items()
        if "{trip_id}" in path
        for method in operations
    }
    defined = _api_routes()

    assert mounted == set(EXPECTED), "add new trip routes to EXPECTED with their role"
    for key in mounted:
        roles = _declared_roles(defined[key].dependant)
        assert roles == [EXPECTED[key].role], f"{key} declares {roles}"


@pytest.fixture
def ctx(
    as_user: UserClientFactory,
    user_ids: dict[str, str],
    control: httpx.Client,
    app_settings: AppSettings,
) -> Ctx:
    planned = plan_trip(as_user, user_ids)  # ana organizer, ben editor, cai viewer; hotel
    ben = as_user("ben")
    booked_item_id, version = add_item(ben, planned.trip_id, TRAM, planned.version)
    booked = book_reviewed(ben, planned.trip_id, booked_item_id)
    assert booked.status_code == 201, booked.text
    revision = review(ben, planned.trip_id, planned.item_id)["current"]["revision"]
    document = ben.post(f"/trips/{planned.trip_id}/documents")
    assert document.status_code == 202, document.text
    engine = make_engine(APP_TEST_DATABASE_URL)
    try:
        run_document_sweep(make_session_factory(engine), app_settings)  # make it downloadable
    finally:
        engine.dispose()
    return Ctx(
        planned.trip_id,
        version,
        planned.item_id,
        revision,
        booked_item_id,
        booked.json()["id"],
        document.json()["id"],
        user_ids,
    )


def _snapshot(organizer: httpx.Client, trip_id: str) -> Any:
    trip = organizer.get(f"/trips/{trip_id}").json()
    itinerary = organizer.get(f"/trips/{trip_id}/itinerary").json()
    bookings = organizer.get(f"/trips/{trip_id}/bookings").json()
    documents = organizer.get(f"/trips/{trip_id}/documents").json()
    return (
        trip["version"],
        trip["members"],
        [i["id"] for i in itinerary["items"]],
        [(b["id"], b["status"]) for b in bookings],
        [d["id"] for d in documents],
    )


@pytest.mark.parametrize("handle", ["ana", "ben", "cai", "dev"])
@pytest.mark.parametrize("route", ROUTES, ids=lambda r: f"{r[0]} {r[1]}")
def test_permission_matrix(
    as_user: UserClientFactory, ctx: Ctx, route: tuple[str, str], handle: str
) -> None:
    call = EXPECTED[route]
    method = route[0]
    role = ROLE_OF.get(handle)
    before = _snapshot(as_user("ana"), ctx.trip_id)

    response = _send(as_user(handle), method, call, ctx)

    if role is None:
        assert response.status_code == 404, response.text
    elif RANK[role] < RANK[call.role]:
        assert response.status_code == 403, response.text
        assert response.json()["error"]["code"] == "FORBIDDEN"
    else:
        assert response.status_code == call.success, response.text
        return
    assert _snapshot(as_user("ana"), ctx.trip_id) == before  # a refused call changes nothing


def _without_request_id(response: httpx.Response) -> tuple[int, Any]:
    body = response.json()
    body.pop("request_id", None)
    return response.status_code, body


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: f"{r[0]} {r[1]}")
def test_nonmember_and_missing_trip_are_indistinguishable(
    as_user: UserClientFactory, ctx: Ctx, route: tuple[str, str]
) -> None:
    call = EXPECTED[route]
    missing = dataclasses.replace(ctx, trip_id=str(uuid.uuid4()))

    outsider = _send(as_user("dev"), route[0], call, ctx)
    nonexistent = _send(as_user("dev"), route[0], call, missing)

    assert outsider.status_code == 404
    assert _without_request_id(outsider) == _without_request_id(nonexistent)


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: f"{r[0]} {r[1]}")
def test_anonymous_requests_are_401(anon: httpx.Client, ctx: Ctx, route: tuple[str, str]) -> None:
    response = _send(anon, route[0], EXPECTED[route], ctx)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "NOT_AUTHENTICATED"


# MCP tools: every trip-scoped tool, for every role. All are read-only, so every member may use
# them; an outsider gets exactly what a missing trip gets. A new tool fails
# test_every_mcp_tool_is_in_the_matrix until it is added here.
MCP_TRIP_TOOLS: dict[str, Callable[[Ctx], dict[str, Any]]] = {
    "get_trip": lambda c: {"trip_id": c.trip_id},
    "get_itinerary_and_budget": lambda c: {"trip_id": c.trip_id},
    "search_options": lambda c: {"trip_id": c.trip_id, "category": "activity", "destination": 0},
    "get_offer": lambda c: {"trip_id": c.trip_id, "offer_id": "act-lis-tram-p2"},
}
MCP_USER_TOOLS = {"list_my_trips"}  # not trip-scoped: lists only the caller's own trips


def _mcp_token(app_settings: AppSettings, ctx: Ctx, handle: str) -> str:
    return mcp_tokens.mint(app_settings, uuid.UUID(ctx.user_ids[handle]))


def test_every_mcp_tool_is_in_the_matrix(app_url: str, app_settings: AppSettings, ctx: Ctx) -> None:
    names = {t.name for t in mcp_list_tools(app_url, _mcp_token(app_settings, ctx, "cai"))}
    assert names == set(MCP_TRIP_TOOLS) | MCP_USER_TOOLS


@pytest.mark.parametrize("handle", ["ana", "ben", "cai", "dev"])
@pytest.mark.parametrize("tool", sorted(MCP_TRIP_TOOLS))
def test_mcp_permission_matrix(
    app_url: str, app_settings: AppSettings, ctx: Ctx, tool: str, handle: str
) -> None:
    token = _mcp_token(app_settings, ctx, handle)
    result = mcp_call_tool(app_url, token, tool, MCP_TRIP_TOOLS[tool](ctx))

    if handle in ROLE_OF:
        assert not result.is_error, mcp_text_of(result)
        return
    missing = dataclasses.replace(ctx, trip_id=str(uuid.uuid4()))
    nonexistent = mcp_call_tool(app_url, token, tool, MCP_TRIP_TOOLS[tool](missing))
    assert result.is_error and nonexistent.is_error
    assert mcp_text_of(result) == mcp_text_of(nonexistent)
    assert mcp_text_of(result).endswith("Trip not found.")


def test_list_my_trips_shows_only_the_callers_trips(
    app_url: str, app_settings: AppSettings, ctx: Ctx
) -> None:
    for handle in ("cai", "dev"):
        result = mcp_call_tool(app_url, _mcp_token(app_settings, ctx, handle), "list_my_trips")
        ids = [t["id"] for t in json.loads(mcp_text_of(result))]
        assert (ctx.trip_id in ids) is (handle in ROLE_OF)
