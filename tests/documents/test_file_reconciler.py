"""The worker's periodic file check: ready files still match their hash, files nothing points
to (and abandoned temporary files) are removed, and nothing an attempt may still use is."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings as AppSettings
from app.documents import generation, storage
from app.worker import Worker, reconcile_document_files, run_document_sweep
from tests.support.app_server import UserClientFactory
from tests.support.bookings import TRAM, Planned, add_item, db_rows

pytestmark = pytest.mark.integration


class Crash(BaseException):
    pass


def crash(*_: Any, **__: Any) -> Any:
    raise Crash


def request(client: httpx.Client, trip_id: str) -> str:
    response = client.post(f"/trips/{trip_id}/documents")
    assert response.status_code == 202, response.text
    document_id: str = response.json()["id"]
    return document_id


def status_of(client: httpx.Client, trip_id: str, document_id: str) -> dict[str, Any]:
    body: dict[str, Any] = client.get(f"/trips/{trip_id}/documents/{document_id}").json()
    return body


def ready_path(settings: AppSettings, document_id: str) -> Path:
    (row,) = db_rows(
        "SELECT path FROM document_events WHERE document_id = :d AND status = 'ready'",
        d=document_id,
    )
    return Path(settings.documents_dir) / row["path"]


def age(path: Path, seconds: float, now: datetime) -> None:
    then = (now - timedelta(seconds=seconds)).timestamp()
    os.utime(path, (then, then))


@pytest.mark.parametrize("damage", ["tamper", "delete"])
def test_damaged_or_missing_file_detected_by_reconciler(
    as_user: UserClientFactory,
    planned: Planned,
    settings: AppSettings,
    sessions: sessionmaker[Session],
    damage: str,
) -> None:
    ben = as_user("ben")
    document_id = request(ben, planned.trip_id)
    run_document_sweep(sessions, settings)
    path = ready_path(settings, document_id)
    path.write_bytes(b"x") if damage == "tamper" else path.unlink()

    report = reconcile_document_files(sessions, settings)

    assert report.damaged == 1
    shown = status_of(ben, planned.trip_id, document_id)
    assert shown["status"] == "failed"
    assert "integrity" in shown["error"]


def test_intact_files_are_left_alone(
    as_user: UserClientFactory,
    planned: Planned,
    settings: AppSettings,
    sessions: sessionmaker[Session],
) -> None:
    ben = as_user("ben")
    document_id = request(ben, planned.trip_id)
    run_document_sweep(sessions, settings)
    before = ready_path(settings, document_id).read_bytes()

    report = reconcile_document_files(sessions, settings)

    assert (report.damaged, report.removed) == (0, 0)
    assert status_of(ben, planned.trip_id, document_id)["status"] == "ready"
    assert ready_path(settings, document_id).read_bytes() == before


def test_reconciler_removes_old_orphans_but_not_fresh_files(
    as_user: UserClientFactory,
    planned: Planned,
    settings: AppSettings,
    sessions: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ben = as_user("ben")
    root = Path(settings.documents_dir)

    # Document A: attempt 1 published then crashed; attempt 2 finished. File 1 is an orphan.
    a = request(ben, planned.trip_id)
    now = datetime.now(UTC)
    with monkeypatch.context() as patch:
        patch.setattr(generation, "_record_ready", crash)
        with pytest.raises(Crash):
            run_document_sweep(sessions, settings, now)
    run_document_sweep(sessions, settings, now + timedelta(seconds=61))
    orphan = root / planned.trip_id / f"{a}.1.html"
    kept_a = ready_path(settings, a)

    # Document B: published, then crashed; still leased, so an attempt may yet record it.
    add_item(ben, planned.trip_id, TRAM, planned.version)
    b = request(ben, planned.trip_id)
    with monkeypatch.context() as patch:
        patch.setattr(generation, "_record_ready", crash)
        with pytest.raises(Crash):
            run_document_sweep(sessions, settings, now + timedelta(seconds=62))
    in_flight = root / planned.trip_id / f"{b}.1.html"

    # Temporary files: one abandoned long ago, one being written right now.
    old_tmp, fresh_tmp = root / storage.TMP / "old.tmp", root / storage.TMP / "fresh.tmp"
    old_tmp.write_bytes(b"partial")
    fresh_tmp.write_bytes(b"partial")
    age(old_tmp, 3600, now)

    report = reconcile_document_files(sessions, settings, now)

    assert not orphan.exists()
    assert not old_tmp.exists()
    assert kept_a.exists() and in_flight.exists() and fresh_tmp.exists()
    assert report.removed == 2
    assert status_of(ben, planned.trip_id, a)["status"] == "ready"


def test_worker_checks_files_at_most_once_per_interval(
    settings: AppSettings, sessions: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[datetime] = []
    monkeypatch.setattr(
        "app.worker.reconcile_document_files", lambda _s, _c, now: calls.append(now)
    )
    worker = Worker(sessions, None, settings, poll_seconds=1)  # type: ignore[arg-type]
    now = datetime.now(UTC)

    for offset in (0, 10, 59, 60, 61, 125):
        worker.maybe_reconcile_files(now + timedelta(seconds=offset))

    assert calls == [now, now + timedelta(seconds=60), now + timedelta(seconds=125)]
