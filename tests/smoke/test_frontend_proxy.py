"""Smoke tests through the real nginx in front of the API (ADR 0016), against `docker compose`.

Run with `make smoke-frontend` (starts the stack). Excluded from `make check`: they need the
built images. They act as the `dev` test identity, which is not on the demo trip, and create
one small trip per run.
"""

import os
import queue
import re
import threading
import time
import uuid
from collections.abc import Iterator

import httpx
import pytest

pytestmark = pytest.mark.smoke

BASE = os.environ.get("FRONTEND_URL", "http://localhost:8080")
CSRF = {"X-Requested-With": "travel-planner"}
# Server polls trip_events every APP_EVENTS_POLL_SECONDS (1 s); a buffering proxy holds small
# events back far longer than this.
PROMPT_SECONDS = 2.5


@pytest.fixture(scope="module")
def site() -> Iterator[httpx.Client]:
    with httpx.Client(base_url=BASE, timeout=10) as client:
        deadline = time.monotonic() + 60
        while True:
            try:
                if client.get("/").status_code == 200:
                    break
            except httpx.TransportError:
                pass
            if time.monotonic() > deadline:
                pytest.fail(f"nothing serving {BASE}: start the stack (make smoke-frontend)")
            time.sleep(1)
        yield client


@pytest.fixture(scope="module")
def session(site: httpx.Client) -> httpx.Client:
    """Logged in as `dev` through the proxy (the cookie is set and sent back by nginx)."""
    users = site.get("/api/auth/users").json()
    dev = next(u for u in users if u["handle"] == "dev")
    response = site.post("/api/auth/login", json={"user_id": dev["id"]}, headers=CSRF)
    assert response.status_code == 200, response.text
    return site


def test_index_and_its_assets_are_served(site: httpx.Client) -> None:
    index = site.get("/")
    assert index.headers["content-type"].startswith("text/html")
    assert '<div id="root">' in index.text
    script = re.search(r'src="(/assets/[^"]+\.js)"', index.text)
    assert script, index.text
    asset = site.get(script.group(1))
    assert asset.status_code == 200
    assert "javascript" in asset.headers["content-type"]


def test_unknown_paths_fall_back_to_the_app(site: httpx.Client) -> None:
    response = site.get("/some/deep/link")
    assert response.status_code == 200
    assert '<div id="root">' in response.text


def test_api_is_proxied_with_the_session_cookie(session: httpx.Client) -> None:
    me = session.get("/api/auth/me")
    assert me.status_code == 200, me.text
    assert me.json()["handle"] == "dev"


def test_mutations_without_the_csrf_header_are_refused_through_the_proxy(
    session: httpx.Client,
) -> None:
    response = session.post("/api/trips", json={})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CSRF_HEADER_MISSING"


def test_mcp_is_not_exposed_through_the_proxy(site: httpx.Client) -> None:
    response = site.post("/mcp/", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    # nginx answers from its static files (405 for POST); the API's MCP endpoint would answer
    # 401 with a WWW-Authenticate challenge.
    assert response.status_code != 401
    assert "www-authenticate" not in response.headers
    assert "jsonrpc" not in response.text


def _read_events(client: httpx.Client, url: str, out: "queue.Queue[tuple[float, str]]") -> None:
    with client.stream("GET", url, timeout=httpx.Timeout(10, read=30)) as response:
        out.put((time.monotonic(), f"status:{response.status_code}"))
        for line in response.iter_lines():
            if line.startswith("event:"):
                out.put((time.monotonic(), line.removeprefix("event:").strip()))


def _next_event(events: "queue.Queue[tuple[float, str]]", name: str, within: float) -> float:
    deadline = time.monotonic() + within
    while (left := deadline - time.monotonic()) > 0:
        try:
            at, event = events.get(timeout=left)
        except queue.Empty:
            break
        if event == name:
            return at
    pytest.fail(f"no `{name}` event through the proxy within {within} s (buffered?)")


def test_events_reach_the_browser_through_nginx_without_buffering(session: httpx.Client) -> None:
    trip = session.post(
        "/api/trips",
        headers=CSRF,
        json={
            "name": f"Smoke {uuid.uuid4().hex[:6]}",
            "origin": "Madrid",
            "travelers": 1,
            "budget": "100.00",
            "destinations": [
                {"name": "Lisbon", "starts_on": "2027-05-01", "ends_on": "2027-05-03"}
            ],
        },
    )
    assert trip.status_code == 201, trip.text
    trip_id, version = trip.json()["id"], trip.json()["version"]

    events: queue.Queue[tuple[float, str]] = queue.Queue()
    stream = httpx.Client(base_url=BASE, cookies=session.cookies)
    reader = threading.Thread(
        target=_read_events, args=(stream, f"/api/trips/{trip_id}/events", events), daemon=True
    )
    opened = time.monotonic()
    reader.start()
    try:
        assert _next_event(events, "ready", PROMPT_SECONDS) - opened < PROMPT_SECONDS

        changed = time.monotonic()
        patch = session.patch(
            f"/api/trips/{trip_id}",
            headers=CSRF,
            json={"expected_version": version, "name": "Smoke renamed"},
        )
        assert patch.status_code == 200, patch.text
        assert _next_event(events, "trip", PROMPT_SECONDS) - changed < PROMPT_SECONDS
    finally:
        stream.close()
