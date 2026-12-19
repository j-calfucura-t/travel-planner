"""Every change to a trip's state is recorded as a trip event in the same transaction, and a
trip's events become visible in id order (a stream that has sent id N never later finds a
smaller id appear)."""

import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import DBAPIError

from app.db import make_engine, make_session_factory
from app.events import service as events
from app.events.models import TripEvent
from tests.support.app_server import APP_TEST_DATABASE_URL, UserClientFactory
from tests.support.bookings import TRAM, Planned, add_item, book_reviewed, db_rows, plan_trip

pytestmark = pytest.mark.integration


@pytest.fixture
def planned(as_user: UserClientFactory, user_ids: dict[str, str]) -> Planned:
    return plan_trip(as_user, user_ids)


def trip_events(trip_id: str) -> list[dict[str, Any]]:
    return db_rows(
        "SELECT id, kind, ref_id FROM trip_events WHERE trip_id = :t ORDER BY id", t=trip_id
    )


Change = Callable[[UserClientFactory, Planned, dict[str, str]], httpx.Response]


def _trip_update(u: UserClientFactory, p: Planned, _: dict[str, str]) -> httpx.Response:
    return u("ana").patch(
        f"/trips/{p.trip_id}", json={"expected_version": p.version, "name": "Renamed"}
    )


def _add(u: UserClientFactory, p: Planned, _: dict[str, str]) -> httpx.Response:
    return u("ben").post(
        f"/trips/{p.trip_id}/itinerary/items",
        json={"expected_version": p.version, "offer_id": TRAM},
    )


def _remove(u: UserClientFactory, p: Planned, _: dict[str, str]) -> httpx.Response:
    return u("ben").delete(
        f"/trips/{p.trip_id}/itinerary/items/{p.item_id}",
        params={"expected_version": p.version},
    )


def _reorder(u: UserClientFactory, p: Planned, _: dict[str, str]) -> httpx.Response:
    return u("ben").put(
        f"/trips/{p.trip_id}/itinerary/order",
        json={"expected_version": p.version, "item_ids": [p.item_id]},
    )


def _set_member(u: UserClientFactory, p: Planned, ids: dict[str, str]) -> httpx.Response:
    return u("ana").put(f"/trips/{p.trip_id}/members/{ids['dev']}", json={"role": "viewer"})


def _remove_member(u: UserClientFactory, p: Planned, ids: dict[str, str]) -> httpx.Response:
    return u("ana").delete(f"/trips/{p.trip_id}/members/{ids['cai']}")


def _book(u: UserClientFactory, p: Planned, _: dict[str, str]) -> httpx.Response:
    return book_reviewed(u("ben"), p.trip_id, p.item_id)


def _document(u: UserClientFactory, p: Planned, _: dict[str, str]) -> httpx.Response:
    return u("ben").post(f"/trips/{p.trip_id}/documents")


CHANGES: dict[str, tuple[Change, str]] = {
    "trip update": (_trip_update, "trip"),
    "add item": (_add, "itinerary"),
    "remove item": (_remove, "itinerary"),
    "reorder": (_reorder, "itinerary"),
    "set member": (_set_member, "members"),
    "remove member": (_remove_member, "members"),
    "booking": (_book, "booking"),
    "document": (_document, "document"),
}


@pytest.mark.parametrize("name", CHANGES)
def test_every_state_change_records_an_event(
    as_user: UserClientFactory, planned: Planned, user_ids: dict[str, str], name: str
) -> None:
    change, kind = CHANGES[name]
    before = trip_events(planned.trip_id)

    response = change(as_user, planned, user_ids)

    assert response.status_code < 300, response.text
    new = trip_events(planned.trip_id)[len(before) :]
    assert kind in [e["kind"] for e in new], new


def test_failed_write_records_no_event(as_user: UserClientFactory, planned: Planned) -> None:
    before = trip_events(planned.trip_id)

    stale = as_user("ben").post(
        f"/trips/{planned.trip_id}/itinerary/items",
        json={"expected_version": planned.version - 1, "offer_id": TRAM},
    )

    assert stale.status_code == 409
    assert trip_events(planned.trip_id) == before


def test_itinerary_event_names_the_new_version(
    as_user: UserClientFactory, planned: Planned
) -> None:
    _, version = add_item(as_user("ben"), planned.trip_id, TRAM, planned.version)

    last = trip_events(planned.trip_id)[-1]
    assert (last["kind"], last["ref_id"]) == ("itinerary", str(version))


def test_event_ids_commit_in_order_per_trip(planned: Planned) -> None:
    """A holds an event uncommitted; B records later. Readers must not see B before A commits,
    or a stream that already sent B would never send A."""
    engine = make_engine(APP_TEST_DATABASE_URL)
    sessions = make_session_factory(engine)
    trip_id = uuid.UUID(planned.trip_id)
    start = db_rows("SELECT coalesce(max(id), 0) AS m FROM trip_events")[0]["m"]

    def visible() -> list[str]:
        with sessions() as s:
            rows = s.scalars(
                select(TripEvent.ref_id)
                .where(TripEvent.trip_id == trip_id, TripEvent.id > start)
                .order_by(TripEvent.id)
            )
            return list(rows)

    def record_b() -> None:
        with sessions() as s:
            events.record(s, trip_id, "test", "B", datetime.now(UTC))
            s.commit()

    try:
        with sessions() as a:
            events.record(a, trip_id, "test", "A", datetime.now(UTC))
            a.flush()
            b = threading.Thread(target=record_b)
            b.start()
            time.sleep(0.5)
            seen_while_a_open = visible()
            a.commit()
        b.join(timeout=5)
        seen_after = visible()
        with sessions() as s:
            count = s.scalar(select(func.count()).where(TripEvent.trip_id == trip_id))
    finally:
        engine.dispose()

    assert seen_while_a_open == []
    assert seen_after == ["A", "B"]
    assert count is not None and count >= 2


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE trip_events SET kind = 'x' WHERE trip_id = :t",
        "DELETE FROM trip_events WHERE trip_id = :t",
    ],
)
def test_trip_events_reject_update_and_delete(
    as_user: UserClientFactory, planned: Planned, statement: str
) -> None:
    assert trip_events(planned.trip_id)  # adding the item recorded one
    engine = create_engine(APP_TEST_DATABASE_URL)
    try:
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as conn:
            conn.execute(text(statement), {"t": planned.trip_id})
    finally:
        engine.dispose()
