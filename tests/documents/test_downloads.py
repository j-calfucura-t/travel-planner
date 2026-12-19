"""US-10: any participant downloads a ready document; the bytes served are checked against the
hash recorded when the file was published. A damaged or missing file is never served: the
document is marked failed so it can be generated again."""

import hashlib
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings as AppSettings
from app.worker import run_document_sweep
from tests.support.app_server import UserClientFactory
from tests.support.bookings import Planned, db_rows, plan_trip

pytestmark = pytest.mark.integration


def ready_document(
    client: httpx.Client, trip_id: str, sessions: sessionmaker[Session], settings: AppSettings
) -> dict[str, Any]:
    created = client.post(f"/trips/{trip_id}/documents").json()
    run_document_sweep(sessions, settings)
    body: dict[str, Any] = client.get(f"/trips/{trip_id}/documents/{created['id']}").json()
    assert body["status"] == "ready"
    return body


def file_path(settings: AppSettings, document_id: str) -> Path:
    (row,) = db_rows(
        "SELECT path FROM document_events WHERE document_id = :d AND status = 'ready'",
        d=document_id,
    )
    return Path(settings.documents_dir) / row["path"]


def download(client: httpx.Client, document: dict[str, Any]) -> httpx.Response:
    return client.get(document["download_url"].removeprefix("/api"))


def test_viewer_downloads_ready_document_with_verified_hash(
    as_user: UserClientFactory,
    planned: Planned,
    settings: AppSettings,
    sessions: sessionmaker[Session],
) -> None:
    document = ready_document(as_user("ben"), planned.trip_id, sessions, settings)

    response = download(as_user("cai"), document)

    assert response.status_code == 200, response.text
    assert hashlib.sha256(response.content).hexdigest() == document["sha256"]
    assert response.content == file_path(settings, document["id"]).read_bytes()
    headers = response.headers
    assert headers["content-type"] == "text/html; charset=utf-8"
    assert headers["content-disposition"].startswith("attachment; filename=")
    assert headers["content-disposition"].endswith(f'-v{document["trip_version"]}.html"')
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["content-security-policy"].startswith("default-src 'none'")
    assert headers["cache-control"] == "no-store"
    assert headers["etag"] == f'"{document["sha256"]}"'


def test_download_before_ready_is_409(as_user: UserClientFactory, planned: Planned) -> None:
    ben = as_user("ben")
    created = ben.post(f"/trips/{planned.trip_id}/documents").json()

    response = ben.get(f"/trips/{planned.trip_id}/documents/{created['id']}/file")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DOCUMENT_NOT_READY"
    assert response.json()["document"]["status"] == "queued"


@pytest.mark.parametrize("damage", ["tamper", "delete"])
def test_damaged_file_detected_on_download(
    as_user: UserClientFactory,
    planned: Planned,
    settings: AppSettings,
    sessions: sessionmaker[Session],
    damage: str,
) -> None:
    ben = as_user("ben")
    document = ready_document(ben, planned.trip_id, sessions, settings)
    path = file_path(settings, document["id"])
    if damage == "tamper":
        path.write_bytes(path.read_bytes().replace(b"Costs", b"C0sts"))
    else:
        path.unlink()

    response = download(as_user("cai"), document)  # a viewer's download detects it

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DOCUMENT_DAMAGED"
    shown = ben.get(f"/trips/{planned.trip_id}/documents/{document['id']}").json()
    assert (shown["status"], shown["download_url"]) == ("failed", None)
    assert "integrity" in shown["error"]
    assert download(ben, document).json()["error"]["code"] == "DOCUMENT_NOT_READY"
    again = ben.post(f"/trips/{planned.trip_id}/documents")
    assert again.status_code == 202  # generated anew


def test_foreign_document_file_is_404(
    as_user: UserClientFactory,
    user_ids: dict[str, str],
    planned: Planned,
    settings: AppSettings,
    sessions: sessionmaker[Session],
) -> None:
    other = plan_trip(as_user, user_ids)
    foreign = ready_document(as_user("ben"), other.trip_id, sessions, settings)

    response = as_user("ben").get(f"/trips/{planned.trip_id}/documents/{foreign['id']}/file")

    assert response.status_code == 404
