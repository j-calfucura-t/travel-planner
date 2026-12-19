"""Schema changes go through Alembic; readiness reflects database and migration state."""

import httpx
import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

import app.models  # noqa: F401  (registers every table on Base.metadata)
from app.config import Settings as AppSettings
from app.db import Base
from app.main import create_app
from tests.support.app_server import alembic_config

pytestmark = pytest.mark.integration


def test_upgrade_from_empty_database_reaches_head(migrated_app_db: str) -> None:
    head = ScriptDirectory.from_config(alembic_config(migrated_app_db)).get_current_head()
    engine = create_engine(migrated_app_db)
    with engine.connect() as conn:
        current = MigrationContext.configure(conn).get_current_revision()
        users = conn.scalar(text("SELECT count(*) FROM users"))
    engine.dispose()
    assert current == head
    assert users == 4


def test_models_match_migrations(migrated_app_db: str) -> None:
    """Autogenerate finds nothing to do: every model change has a migration."""
    engine = create_engine(migrated_app_db)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    engine.dispose()
    assert diff == []


def test_healthz_and_readyz(app_url: str) -> None:
    assert httpx.get(f"{app_url}/healthz").json() == {"status": "ok"}
    ready = httpx.get(f"{app_url}/readyz")
    assert ready.status_code == 200, ready.text
    assert ready.json()["migrations"] == "at_head"


def test_readyz_fails_when_database_unreachable(app_settings: AppSettings) -> None:
    unreachable = "postgresql+psycopg://travel:travel@127.0.0.1:1/none"
    app = create_app(app_settings.model_copy(update={"database_url": unreachable}))
    response = TestClient(app).get("/readyz")  # no lifespan: no startup DB access
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "NOT_READY"
