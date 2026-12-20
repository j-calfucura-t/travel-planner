"""Fixtures: live provider mock on a real port, backed by real Postgres (MOCK_TEST_DATABASE_URL).

Registered for the whole suite by tests/conftest.py.

Every test starts from a deliberate fixture reset. Clients validate every /v1 response
against the contract.
"""

import os
import socket
import threading
import time
from collections.abc import Callable, Iterator

import httpx
import pytest
import uvicorn

from provider_mock.config import Settings
from provider_mock.main import create_app
from tests.support.openapi import contract_hook

APP_TOKEN = "travel-demo-token"
OTHER_TOKEN = "other-demo-token"
CONTROL_TOKEN = "test-control-token"
TEST_DATABASE_URL = os.environ.get(
    "MOCK_TEST_DATABASE_URL", "postgresql+psycopg://travel:travel@localhost:5433/provider_test"
)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


@pytest.fixture(scope="session")
def mock_settings() -> Settings:
    return Settings(
        database_url=TEST_DATABASE_URL,
        tokens=f"{APP_TOKEN}:app,{OTHER_TOKEN}:other",
        control_enabled=True,
        control_token=CONTROL_TOKEN,
        quote_validity_seconds=900,
        supplier_timeout_ms=300,
    )


@pytest.fixture(scope="session")
def mock_url(mock_settings: Settings) -> Iterator[str]:
    port = _free_port()
    config = uvicorn.Config(
        create_app(mock_settings), host="127.0.0.1", port=port, log_level="warning"
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            pytest.fail(f"provider mock did not start; is Postgres up? ({TEST_DATABASE_URL})")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def control(mock_url: str) -> Iterator[httpx.Client]:
    with httpx.Client(
        base_url=f"{mock_url}/_control", headers={"X-Control-Token": CONTROL_TOKEN}, timeout=10
    ) as client:
        client.post("/reset").raise_for_status()
        yield client
        # Faults outlive the test otherwise, and break later tests that never touch /_control.
        client.delete("/faults").raise_for_status()


ClientFactory = Callable[..., httpx.Client]


@pytest.fixture
def make_client(mock_url: str, control: httpx.Client) -> Iterator[ClientFactory]:
    """New contract-validating client per call (one per thread in concurrency tests)."""
    clients: list[httpx.Client] = []

    def factory(token: str = APP_TOKEN, timeout: float = 10) -> httpx.Client:
        client = httpx.Client(
            base_url=f"{mock_url}/v1",
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
            event_hooks={"response": [contract_hook]},
        )
        clients.append(client)
        return client

    yield factory
    for client in clients:
        client.close()


@pytest.fixture
def provider(make_client: ClientFactory) -> httpx.Client:
    return make_client(APP_TOKEN)


@pytest.fixture
def other_provider(make_client: ClientFactory) -> httpx.Client:
    return make_client(OTHER_TOKEN)
