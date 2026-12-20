"""Fixtures: the application on a real port, against a freshly migrated APP_TEST_DATABASE_URL.

The schema is dropped and rebuilt with `alembic upgrade head` once per session, so every run
proves the migrations work from an empty database. Each test starts with empty trip data
(seeded test identities are kept). Registered for the whole suite by tests/conftest.py.
"""

import os
import socket
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest
import uvicorn
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.assistant.llm.base import LLMClient
from app.config import Settings as AppSettings
from app.main import create_app
from tests.support.mock_server import APP_TOKEN

ROOT = Path(__file__).resolve().parents[2]
APP_TEST_DATABASE_URL = os.environ.get(
    "APP_TEST_DATABASE_URL", "postgresql+psycopg://travel:travel@localhost:5433/app_test"
)
SESSION_SECRET = "test-session-secret"
CSRF = {"X-Requested-With": "travel-planner"}
HANDLES = ("ana", "ben", "cai", "dev")


def alembic_config(url: str) -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    return config


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


class LiveServer:
    """Runs the application with uvicorn in a background thread, on a free port that is also
    its configured public URL (the assistant reaches /mcp there)."""

    def __init__(self, settings: AppSettings, llm: LLMClient | None = None) -> None:
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.settings = settings.model_copy(update={"public_url": self.url})
        app = create_app(self.settings, llm=llm)
        config = uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="warning")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self) -> "LiveServer":
        self.thread.start()
        deadline = time.monotonic() + 15
        while not self.server.started:
            if not self.thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError("live server did not start; is Postgres up (make db)?")
            time.sleep(0.05)
        return self

    def __exit__(self, *exc: object) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)


@pytest.fixture(scope="session")
def app_settings(mock_url: str, tmp_path_factory: pytest.TempPathFactory) -> AppSettings:
    return AppSettings(
        documents_dir=str(tmp_path_factory.mktemp("documents")),
        database_url=APP_TEST_DATABASE_URL,
        session_secret=SESSION_SECRET,
        dev_login_enabled=True,
        provider_base_url=f"{mock_url}/v1",
        provider_token=APP_TOKEN,
        provider_read_timeout_seconds=1.0,
        events_poll_seconds=0.1,
    )


@pytest.fixture(scope="session")
def migrated_app_db() -> str:
    engine = create_engine(APP_TEST_DATABASE_URL)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()
    command.upgrade(alembic_config(APP_TEST_DATABASE_URL), "head")
    return APP_TEST_DATABASE_URL


@pytest.fixture(scope="session")
def app_url(app_settings: AppSettings, migrated_app_db: str) -> Iterator[str]:
    with LiveServer(app_settings) as server:
        yield server.url


@pytest.fixture
def clean_app_db(migrated_app_db: str) -> None:
    """Empty every table except the seeded identities and Alembic's version table."""
    engine = create_engine(migrated_app_db)
    with engine.begin() as conn:
        tables = conn.scalars(
            text(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                "AND tablename NOT IN ('users', 'alembic_version')"
            )
        ).all()
        if tables:
            conn.execute(text(f"TRUNCATE {', '.join(tables)} CASCADE"))
    engine.dispose()


@pytest.fixture
def anon(app_url: str, clean_app_db: None) -> Iterator[httpx.Client]:
    """Not logged in, but sends the CSRF header."""
    with httpx.Client(base_url=f"{app_url}/api", headers=CSRF, timeout=10) as client:
        yield client


@pytest.fixture
def user_ids(anon: httpx.Client) -> dict[str, str]:
    users = anon.get("/auth/users").json()
    return {u["handle"]: u["id"] for u in users}


UserClientFactory = Callable[[str], httpx.Client]


@pytest.fixture
def as_user(app_url: str, user_ids: dict[str, str]) -> Iterator[UserClientFactory]:
    """New logged-in client per call: as_user("ana")."""
    clients: list[httpx.Client] = []

    def login(handle: str) -> httpx.Client:
        client = httpx.Client(base_url=f"{app_url}/api", headers=CSRF, timeout=10)
        client.post("/auth/login", json={"user_id": user_ids[handle]}).raise_for_status()
        clients.append(client)
        return client

    yield login
    for client in clients:
        client.close()
