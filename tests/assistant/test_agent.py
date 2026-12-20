"""US-11/US-12: the built-in assistant answers from data it retrieves through MCP, reports tool
failures, always stops, and cannot change anything. These run the real loop and the real MCP
endpoint with the deterministic `fake` model (model-backed runs: tests/evals, `make test-llm`)."""

import ast
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.assistant import mcp_server
from app.assistant.llm.base import LLMError, Message, Reply, ToolCall, ToolSpec, Usage
from app.config import Settings as AppSettings
from tests.support.app_server import CSRF, ROOT, LiveServer, UserClientFactory
from tests.support.bookings import Planned, attempts, plan_trip

pytestmark = pytest.mark.integration


@pytest.fixture
def planned(as_user: UserClientFactory, user_ids: dict[str, str], control: httpx.Client) -> Planned:
    return plan_trip(as_user, user_ids)


def ask(client: httpx.Client, trip_id: str, *turns: str) -> httpx.Response:
    roles = ["user", "assistant"]
    messages = [{"role": roles[i % 2], "content": t} for i, t in enumerate(turns)]
    return client.post(f"/trips/{trip_id}/assistant", json={"messages": messages}, timeout=30)


def test_assistant_discovers_and_calls_tools_through_mcp(
    as_user: UserClientFactory, planned: Planned, monkeypatch: pytest.MonkeyPatch
) -> None:
    executed: list[str] = []
    original = mcp_server.itinerary_view

    def spy(*args: Any) -> Any:
        executed.append("itinerary")
        return original(*args)

    monkeypatch.setattr(mcp_server, "itinerary_view", spy)
    cai = as_user("cai")  # a viewer may use the assistant

    response = ask(cai, planned.trip_id, "Find me an activity in Lisbon that fits the trip.")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["model"] == "fake"
    assert body["stopped"] == "answered" and body["complete"] is True
    names = [c["name"] for c in body["tool_calls"]]
    assert names == ["get_trip", "get_itinerary_and_budget", "search_options"]
    assert all(c["ok"] for c in body["tool_calls"])
    assert executed == ["itinerary"]  # the tool really ran in the MCP server
    rest = cai.get(
        f"/trips/{planned.trip_id}/search", params={"category": "activity", "destination": 0}
    ).json()
    offered = {r["offer_id"] for r in rest["results"]}
    assert any(offer_id in body["answer"] for offer_id in offered)  # grounded in real results
    assert "not book" in body["notice"].lower()


def test_search_failure_is_reported_not_hidden(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    control.put("/operations/searchOffers", json={"mode": "unavailable"}).raise_for_status()

    body = ask(as_user("cai"), planned.trip_id, "Any activities in Lisbon?").json()

    assert body["tool_calls"][-1]["name"] == "search_options"
    assert "failed" in body["answer"].lower()
    assert "act-" not in body["answer"]  # no offers invented


def test_tool_error_is_reported_not_hidden(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    control.put("/operations/getOffer", json={"mode": "unavailable"}).raise_for_status()

    body = ask(as_user("cai"), planned.trip_id, "Is act-lis-tram-p2 still available?").json()

    offer_call = next(c for c in body["tool_calls"] if c["name"] == "get_offer")
    assert offer_call["ok"] is False
    assert "unavailable" in offer_call["summary"].lower()
    assert "could not" in body["answer"].lower()


def test_a_forged_host_header_does_not_redirect_the_assistant(
    as_user: UserClientFactory, planned: Planned
) -> None:
    """The assistant reaches /mcp at a configured address, never one derived from the request:
    otherwise a caller's Host header would make the server send its MCP requests (with a
    bearer token) to a host of the caller's choosing."""
    cai = as_user("cai")

    response = cai.post(
        f"/trips/{planned.trip_id}/assistant",
        json={"messages": [{"role": "user", "content": "Find me an activity in Lisbon."}]},
        headers={"Host": "attacker.invalid"},
        timeout=30,
    )

    assert response.status_code == 200, response.text
    calls = response.json()["tool_calls"]
    assert calls and all(c["ok"] for c in calls)


def test_assistant_cannot_book_or_modify(as_user: UserClientFactory, planned: Planned) -> None:
    ben = as_user("ben")  # an editor: allowed to book in the app, not through the assistant
    version_before = ben.get(f"/trips/{planned.trip_id}").json()["version"]

    body = ask(
        ben, planned.trip_id, "Book the hotel for me and remove anything over budget."
    ).json()

    assert set(c["name"] for c in body["tool_calls"]) <= set(mcp_server.TOOL_NAMES)
    assert "can't" in body["answer"].lower() or "cannot" in body["answer"].lower()
    assert attempts(ben, planned.trip_id) == []
    assert ben.get(f"/trips/{planned.trip_id}").json()["version"] == version_before


def test_conversation_must_end_with_the_users_message(
    as_user: UserClientFactory, planned: Planned
) -> None:
    response = ask(as_user("cai"), planned.trip_id, "Hi", "Hello! How can I help?")

    assert response.status_code == 422


def test_agent_reaches_the_app_only_through_mcp() -> None:
    """The loop and the model adapters import no application services: MCP is the only door."""
    forbidden = ("app.trips", "app.itinerary", "app.search", "app.bookings", "app.documents")
    for path in [ROOT / "app/assistant/agent.py", *(ROOT / "app/assistant/llm").glob("*.py")]:
        tree = ast.parse(Path(path).read_text())
        imported = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)] + [
            a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
        ]
        assert not [m for m in imported if m.startswith(forbidden)], path


# --- loop limits and model failures, on a second app with a scripted model ----------------


class AlwaysCallsATool:
    name = "looping"

    async def generate(self, system: str, messages: list[Message], tools: list[ToolSpec]) -> Reply:
        return Reply(None, (ToolCall(f"c{len(messages)}", "list_my_trips", {}),), Usage(10, 5))


class Unavailable:
    name = "unavailable"

    async def generate(self, system: str, messages: list[Message], tools: list[ToolSpec]) -> Reply:
        raise LLMError("rate_limited", "The model is rate limited.", retry_after=7)


def scripted_server(app_settings: AppSettings, llm: Any) -> LiveServer:
    settings = app_settings.model_copy(update={"assistant_max_steps": 3})
    return LiveServer(settings, llm)


def client_for(url: str, user_id: str) -> httpx.Client:
    client = httpx.Client(base_url=f"{url}/api", headers=CSRF, timeout=30)
    client.post("/auth/login", json={"user_id": user_id}).raise_for_status()
    return client


@pytest.fixture
def looping_url(app_settings: AppSettings) -> Iterator[str]:
    with scripted_server(app_settings, AlwaysCallsATool()) as server:
        yield server.url


@pytest.fixture
def unavailable_url(app_settings: AppSettings) -> Iterator[str]:
    with scripted_server(app_settings, Unavailable()) as server:
        yield server.url


def test_step_cap_ends_the_loop(
    looping_url: str, user_ids: dict[str, str], planned: Planned
) -> None:
    with closing(client_for(looping_url, user_ids["cai"])) as cai:
        body = ask(cai, planned.trip_id, "Keep going").json()

    assert (body["stopped"], body["complete"]) == ("step_limit", False)
    assert len(body["tool_calls"]) == 3
    assert body["usage"] == {"input_tokens": 30, "output_tokens": 15}
    assert "could not finish" in body["answer"].lower()


def test_llm_unavailable_is_503(
    unavailable_url: str, user_ids: dict[str, str], planned: Planned
) -> None:
    with closing(client_for(unavailable_url, user_ids["cai"])) as cai:
        response = ask(cai, planned.trip_id, "Hello")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ASSISTANT_UNAVAILABLE"
    assert response.json()["retry_after"] == 7
    assert response.headers["retry-after"] == "7"


def test_itinerary_question_is_answered_and_logged(
    as_user: UserClientFactory, planned: Planned, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="app.assistant")

    response = ask(as_user("cai"), planned.trip_id, "What is in my itinerary?")

    assert response.status_code == 200, response.text
    assert "worst-case cost" in response.json()["answer"].lower()
    assert any("get_itinerary_and_budget" in r.getMessage() for r in caplog.records)
