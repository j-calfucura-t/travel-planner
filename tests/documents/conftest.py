"""Document fixtures. The live API and the directly called worker sweep share one documents
directory (app_settings.documents_dir), emptied before each test."""

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings as AppSettings
from app.db import make_engine, make_session_factory
from tests.support.app_server import APP_TEST_DATABASE_URL, UserClientFactory
from tests.support.bookings import Planned, plan_trip


@pytest.fixture
def settings(app_settings: AppSettings) -> AppSettings:
    root = Path(app_settings.documents_dir)
    for child in root.iterdir():
        shutil.rmtree(child) if child.is_dir() else child.unlink()
    return app_settings.model_copy(
        update={
            "document_retry_seconds": 0.0,
            "document_max_attempts": 3,
            "document_lease_seconds": 60.0,
        }
    )


@pytest.fixture
def sessions(migrated_app_db: str) -> Iterator[sessionmaker[Session]]:
    engine = make_engine(APP_TEST_DATABASE_URL)
    yield make_session_factory(engine)
    engine.dispose()


@pytest.fixture
def planned(as_user: UserClientFactory, user_ids: dict[str, str]) -> Planned:
    return plan_trip(as_user, user_ids)
