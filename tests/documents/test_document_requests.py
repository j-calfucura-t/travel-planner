"""US-10: an editor asks for a trip document; it is queued with a frozen snapshot of the trip.

Generation itself is the worker's job (test_generation.py). Here: the request, the snapshot it
freezes, de-duplication of identical states, and the insert-only history."""

import threading
import time
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db import make_engine, make_session_factory
from app.documents import service
from tests.support.app_server import APP_TEST_DATABASE_URL, UserClientFactory
from tests.support.bookings import TRAM, Planned, add_item, db_rows, plan_trip

pytestmark = pytest.mark.integration


@pytest.fixture
def planned(as_user: UserClientFactory, user_ids: dict[str, str]) -> Planned:
    return plan_trip(as_user, user_ids)


def request_document(client: httpx.Client, trip_id: str) -> httpx.Response:
    return client.post(f"/trips/{trip_id}/documents")


def test_request_queues_a_document_with_a_snapshot_of_the_current_trip(
    as_user: UserClientFactory, planned: Planned
) -> None:
    ben = as_user("ben")
    itinerary = ben.get(f"/trips/{planned.trip_id}/itinerary").json()

    response = request_document(ben, planned.trip_id)

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert body["trip_version"] == planned.version
    assert body["download_url"] is None
    (row,) = db_rows("SELECT snapshot FROM documents WHERE id = :id", id=body["id"])
    snapshot = row["snapshot"]
    assert snapshot["trip"]["id"] == planned.trip_id
    assert [i["id"] for i in snapshot["items"]] == [i["id"] for i in itinerary["items"]]
    assert snapshot["budget"] == itinerary["budget"]
    assert "members" not in snapshot["trip"]  # nothing role- or viewer-specific is frozen


def test_snapshot_is_read_in_one_repeatable_read_transaction(
    planned: Planned, user_ids: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Trip and itinerary are read from one database snapshot, even if the caller already
    has a read open (as the authorization dependency leaves one)."""
    seen: list[str] = []
    original = service.itinerary_view

    def spy(session: Session, trip_id: uuid.UUID) -> Any:
        seen.append(session.execute(text("SHOW transaction_isolation")).scalar_one())
        return original(session, trip_id)

    monkeypatch.setattr(service, "itinerary_view", spy)
    engine = make_engine(APP_TEST_DATABASE_URL)
    try:
        with make_session_factory(engine)() as session:
            session.execute(text("SELECT 1"))  # a transaction is already open
            service.request_document(
                session, uuid.UUID(planned.trip_id), uuid.UUID(user_ids["ben"]), "editor"
            )
    finally:
        engine.dispose()

    assert seen == ["repeatable read"]


def test_status_survives_reload(as_user: UserClientFactory, planned: Planned) -> None:
    created = request_document(as_user("ben"), planned.trip_id).json()

    cai = as_user("cai")  # a different session, a viewer
    listed = cai.get(f"/trips/{planned.trip_id}/documents")
    fetched = cai.get(f"/trips/{planned.trip_id}/documents/{created['id']}")

    assert listed.status_code == 200
    assert [d["id"] for d in listed.json()] == [created["id"]]
    assert fetched.status_code == 200
    assert fetched.json() == created


def test_same_state_returns_same_document(as_user: UserClientFactory, planned: Planned) -> None:
    first = request_document(as_user("ben"), planned.trip_id)
    second = request_document(as_user("ana"), planned.trip_id)

    assert (first.status_code, second.status_code) == (202, 200)
    assert second.json()["id"] == first.json()["id"]


def test_concurrent_generate_requests_create_one_document(
    as_user: UserClientFactory, planned: Planned
) -> None:
    clients = [as_user("ben") for _ in range(6)]
    barrier = threading.Barrier(len(clients))
    responses: list[httpx.Response] = []

    def go(client: httpx.Client) -> None:
        barrier.wait()
        responses.append(request_document(client, planned.trip_id))

    threads = [threading.Thread(target=go, args=(c,)) for c in clients]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(r.status_code for r in responses) == [200] * 5 + [202]
    assert len({r.json()["id"] for r in responses}) == 1
    assert len(db_rows("SELECT id FROM documents WHERE trip_id = :t", t=planned.trip_id)) == 1


def test_concurrent_requests_serialize_on_the_trip_even_when_slow(
    planned: Planned, user_ids: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Worst-case interleaving: each request pauses between "is there one?" and "insert".
    Without the per-trip lock both would insert."""
    original = service.latest_events

    def slow(session: Session, document_ids: Any) -> Any:
        found = original(session, document_ids)
        time.sleep(0.5)
        return found

    monkeypatch.setattr(service, "latest_events", slow)
    engine = make_engine(APP_TEST_DATABASE_URL)
    sessions = make_session_factory(engine)
    barrier = threading.Barrier(2)
    created: list[bool] = []

    def go() -> None:
        with sessions() as session:
            barrier.wait()
            _, new = service.request_document(
                session, uuid.UUID(planned.trip_id), uuid.UUID(user_ids["ben"]), "editor"
            )
            created.append(new)

    threads = [threading.Thread(target=go) for _ in range(2)]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        engine.dispose()

    assert sorted(created) == [False, True]
    assert len(db_rows("SELECT id FROM documents WHERE trip_id = :t", t=planned.trip_id)) == 1


def test_later_edit_creates_new_document(as_user: UserClientFactory, planned: Planned) -> None:
    ben = as_user("ben")
    first = request_document(ben, planned.trip_id).json()
    add_item(ben, planned.trip_id, TRAM, planned.version)

    second = request_document(ben, planned.trip_id)

    assert second.status_code == 202
    assert second.json()["id"] != first["id"]
    assert second.json()["trip_version"] == planned.version + 1
    listed = ben.get(f"/trips/{planned.trip_id}/documents").json()
    assert [d["id"] for d in listed] == [second.json()["id"], first["id"]]  # newest first
    (old,) = db_rows("SELECT snapshot FROM documents WHERE id = :id", id=first["id"])
    assert len(old["snapshot"]["items"]) == 1  # the earlier snapshot is untouched


def test_request_is_recorded_as_a_trip_event(as_user: UserClientFactory, planned: Planned) -> None:
    created = request_document(as_user("ben"), planned.trip_id).json()

    rows = db_rows(
        "SELECT kind, ref_id FROM trip_events WHERE trip_id = :t AND kind = 'document'",
        t=planned.trip_id,
    )
    assert rows == [{"kind": "document", "ref_id": created["id"]}]


def test_unknown_or_foreign_document_is_404(
    as_user: UserClientFactory, user_ids: dict[str, str], planned: Planned
) -> None:
    other = plan_trip(as_user, user_ids)
    foreign = request_document(as_user("ben"), other.trip_id).json()

    ben = as_user("ben")
    missing = ben.get(f"/trips/{planned.trip_id}/documents/00000000-0000-4000-8000-000000000000")
    crossed = ben.get(f"/trips/{planned.trip_id}/documents/{foreign['id']}")

    assert (missing.status_code, crossed.status_code) == (404, 404)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE documents SET snapshot_hash = 'x' WHERE id = :id",
        "DELETE FROM documents WHERE id = :id",
        "UPDATE document_events SET status = 'ready' WHERE document_id = :id",
        "DELETE FROM document_events WHERE document_id = :id",
    ],
)
def test_document_history_rejects_update_and_delete(
    as_user: UserClientFactory, planned: Planned, statement: str
) -> None:
    created: dict[str, Any] = request_document(as_user("ben"), planned.trip_id).json()

    engine = create_engine(APP_TEST_DATABASE_URL)
    try:
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as conn:
            conn.execute(text(statement), {"id": created["id"]})
    finally:
        engine.dispose()
