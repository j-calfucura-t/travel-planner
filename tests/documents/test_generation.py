"""US-10: the worker turns a queued document into a file. A document is `ready` only after its
file is fully written, hashed and published under a name that is never reused; failures are
retried and then reported; a crash at any point never leaves a `ready` without its file.

The sweep is called directly with an explicit clock (deterministic)."""

import hashlib
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings as AppSettings
from app.db import make_engine, make_session_factory
from app.documents import generation, storage
from app.documents.render import render_html
from app.worker import run_document_sweep
from tests.support.app_server import APP_TEST_DATABASE_URL, UserClientFactory
from tests.support.bookings import TRAM, Planned, add_item, db_rows, plan_trip

pytestmark = pytest.mark.integration


class Crash(BaseException):
    """The process dies here: nothing after this point runs, no handler sees it."""


@pytest.fixture
def settings(app_settings: AppSettings, tmp_path: Path) -> AppSettings:
    return app_settings.model_copy(
        update={
            "documents_dir": str(tmp_path / "documents"),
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


def request(client: httpx.Client, trip_id: str) -> dict[str, Any]:
    response = client.post(f"/trips/{trip_id}/documents")
    assert response.status_code in (200, 202), response.text
    body: dict[str, Any] = response.json()
    return body


def status(client: httpx.Client, trip_id: str, document_id: str) -> dict[str, Any]:
    body: dict[str, Any] = client.get(f"/trips/{trip_id}/documents/{document_id}").json()
    return body


def ready_events(document_id: str) -> list[dict[str, Any]]:
    return db_rows(
        "SELECT attempt, path, sha256, size_bytes FROM document_events "
        "WHERE document_id = :d AND status = 'ready'",
        d=document_id,
    )


def file_of(settings: AppSettings, event: dict[str, Any]) -> Path:
    return Path(settings.documents_dir) / event["path"]


def test_generate_is_queued_then_worker_makes_it_ready(
    as_user: UserClientFactory,
    planned: Planned,
    settings: AppSettings,
    sessions: sessionmaker[Session],
) -> None:
    ben = as_user("ben")
    created = request(ben, planned.trip_id)
    assert created["status"] == "queued"

    assert run_document_sweep(sessions, settings) == 1

    shown = status(as_user("cai"), planned.trip_id, created["id"])
    assert shown["status"] == "ready"
    assert shown["attempts"] == 1
    assert shown["download_url"].endswith(f"/documents/{created['id']}/file")
    (event,) = ready_events(created["id"])
    content = file_of(settings, event).read_bytes()
    (row,) = db_rows("SELECT snapshot FROM documents WHERE id = :id", id=created["id"])
    assert content == render_html(row["snapshot"])  # rendered from the stored snapshot
    assert hashlib.sha256(content).hexdigest() == event["sha256"] == shown["sha256"]
    assert len(content) == event["size_bytes"] == shown["size_bytes"]
    assert list((Path(settings.documents_dir) / storage.TMP).iterdir()) == []
    kinds = db_rows(
        "SELECT count(*) AS n FROM trip_events WHERE kind = 'document' AND ref_id = :d",
        d=created["id"],
    )
    assert kinds[0]["n"] >= 2  # queued, then running and ready: the UI is told each time


def test_later_edit_creates_new_document_and_old_file_unchanged(
    as_user: UserClientFactory,
    planned: Planned,
    settings: AppSettings,
    sessions: sessionmaker[Session],
) -> None:
    ben = as_user("ben")
    first = request(ben, planned.trip_id)
    run_document_sweep(sessions, settings)
    (old,) = ready_events(first["id"])
    old_bytes = file_of(settings, old).read_bytes()

    add_item(ben, planned.trip_id, TRAM, planned.version)
    second = request(ben, planned.trip_id)
    run_document_sweep(sessions, settings)

    (new,) = ready_events(second["id"])
    assert new["path"] != old["path"]
    assert file_of(settings, old).read_bytes() == old_bytes
    assert hashlib.sha256(old_bytes).hexdigest() == old["sha256"]
    assert file_of(settings, new).read_bytes() != old_bytes


def test_crash_after_publish_before_commit_is_not_ready_then_retried(
    as_user: UserClientFactory,
    planned: Planned,
    settings: AppSettings,
    sessions: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ben = as_user("ben")
    created = request(ben, planned.trip_id)
    now = datetime.now(UTC)

    def crash(*_: Any, **__: Any) -> Any:
        raise Crash

    with monkeypatch.context() as patch:
        patch.setattr(generation, "_record_ready", crash)
        with pytest.raises(Crash):
            run_document_sweep(sessions, settings, now)

    assert status(ben, planned.trip_id, created["id"])["status"] == "running"
    assert ready_events(created["id"]) == []
    orphan = Path(settings.documents_dir) / planned.trip_id / f"{created['id']}.1.html"
    assert orphan.exists()  # published, but the database never said so

    assert run_document_sweep(sessions, settings, now + timedelta(seconds=30)) == 0  # leased
    assert run_document_sweep(sessions, settings, now + timedelta(seconds=61)) == 1

    shown = status(ben, planned.trip_id, created["id"])
    (event,) = ready_events(created["id"])
    assert (shown["status"], shown["attempts"], event["attempt"]) == ("ready", 2, 2)
    assert event["path"] == f"{planned.trip_id}/{created['id']}.2.html"  # a new name
    assert hashlib.sha256(file_of(settings, event).read_bytes()).hexdigest() == event["sha256"]


def test_crash_before_publish_leaves_no_ready_document(
    as_user: UserClientFactory,
    planned: Planned,
    settings: AppSettings,
    sessions: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ben = as_user("ben")
    created = request(ben, planned.trip_id)
    now = datetime.now(UTC)

    def crash(*_: Any, **__: Any) -> Any:
        raise Crash

    with monkeypatch.context() as patch:
        patch.setattr(storage, "_link", crash)
        with pytest.raises(Crash):
            run_document_sweep(sessions, settings, now)

    assert status(ben, planned.trip_id, created["id"])["status"] == "running"
    assert ready_events(created["id"]) == []
    assert not (Path(settings.documents_dir) / planned.trip_id / f"{created['id']}.1.html").exists()
    leftovers = list((Path(settings.documents_dir) / storage.TMP).iterdir())
    assert len(leftovers) == 1  # removed later by the reconciler

    run_document_sweep(sessions, settings, now + timedelta(seconds=61))
    assert status(ben, planned.trip_id, created["id"])["status"] == "ready"


def test_render_failure_retried_then_failed_and_regenerate_succeeds(
    as_user: UserClientFactory,
    planned: Planned,
    settings: AppSettings,
    sessions: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ben = as_user("ben")
    created = request(ben, planned.trip_id)
    now = datetime.now(UTC)

    def broken(_: Any) -> bytes:
        raise ValueError("renderer exploded")

    with monkeypatch.context() as patch:
        patch.setattr(generation, "render_html", broken)
        run_document_sweep(sessions, settings, now)
        between = status(ben, planned.trip_id, created["id"])
        run_document_sweep(sessions, settings, now + timedelta(seconds=1))
        run_document_sweep(sessions, settings, now + timedelta(seconds=2))
        assert run_document_sweep(sessions, settings, now + timedelta(seconds=3)) == 0

    assert (between["status"], between["attempts"]) == ("queued", 1)
    assert "renderer exploded" in between["error"]
    failed = status(ben, planned.trip_id, created["id"])
    assert (failed["status"], failed["attempts"], failed["download_url"]) == ("failed", 3, None)
    assert "renderer exploded" in failed["error"]

    again = ben.post(f"/trips/{planned.trip_id}/documents")  # a failed one does not count
    assert again.status_code == 202
    assert again.json()["id"] != created["id"]
    run_document_sweep(sessions, settings, now + timedelta(seconds=4))
    assert status(ben, planned.trip_id, again.json()["id"])["status"] == "ready"


def test_interrupted_attempts_count_towards_the_limit(
    as_user: UserClientFactory,
    planned: Planned,
    settings: AppSettings,
    sessions: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A document that kills the worker every time ends up failed, not retried forever."""
    ben = as_user("ben")
    created = request(ben, planned.trip_id)
    now = datetime.now(UTC)

    def crash(_: Any) -> bytes:
        raise Crash

    monkeypatch.setattr(generation, "render_html", crash)
    for i in range(3):
        with pytest.raises(Crash):
            run_document_sweep(sessions, settings, now + timedelta(seconds=61 * i))
    run_document_sweep(sessions, settings, now + timedelta(seconds=61 * 3))

    shown = status(ben, planned.trip_id, created["id"])
    assert (shown["status"], shown["attempts"]) == ("failed", 3)
    assert "interrupted" in shown["error"]


def test_publish_never_overwrites_an_existing_file(tmp_path: Path) -> None:
    existing = tmp_path / "trip" / "doc.1.html"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"original")

    with pytest.raises(FileExistsError):
        storage.publish(tmp_path, "trip/doc.1.html", b"replacement")

    assert existing.read_bytes() == b"original"
    assert list((tmp_path / storage.TMP).iterdir()) == []  # the attempt cleaned up after itself


def test_publish_reports_hash_and_size_of_what_is_on_disk(tmp_path: Path) -> None:
    published = storage.publish(tmp_path, "trip/doc.1.html", b"<html>hi</html>")

    on_disk = (tmp_path / "trip" / "doc.1.html").read_bytes()
    assert on_disk == b"<html>hi</html>"
    assert published == storage.Published(
        "trip/doc.1.html", hashlib.sha256(on_disk).hexdigest(), len(on_disk)
    )
