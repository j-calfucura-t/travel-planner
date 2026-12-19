"""US-02, US-09 and recovery after disconnects: a member subscribes to a trip's events.

The stream sends hints (kind and id), never state: on `ready` the client fetches state; after
a disconnect it resumes from Last-Event-ID and receives every event it missed, in order."""

import time
from collections.abc import Iterator
from contextlib import closing
from typing import Any

import httpx
import pytest

from app.config import Settings as AppSettings
from app.events import service
from app.main import create_app
from tests.support.app_server import CSRF, LiveServer, UserClientFactory
from tests.support.bookings import TRAM, Planned, add_item, book_reviewed, db_rows, plan_trip
from tests.support.sse import END, EventStream

pytestmark = pytest.mark.integration


@pytest.fixture
def planned(as_user: UserClientFactory, user_ids: dict[str, str]) -> Planned:
    return plan_trip(as_user, user_ids)


def stream(client: httpx.Client, trip_id: str, last_event_id: str | None = None) -> EventStream:
    headers = {} if last_event_id is None else {"Last-Event-ID": last_event_id}
    return EventStream(client, f"/trips/{trip_id}/events", headers)


def latest_event_id(trip_id: str) -> int:
    (row,) = db_rows(
        "SELECT coalesce(max(id), 0) AS m FROM trip_events WHERE trip_id = :t", t=trip_id
    )
    return int(row["m"])


def next_of(events: EventStream, kind: str, timeout: float = 5.0) -> dict[str, Any]:
    while True:
        event = events.next(timeout)
        assert event is not END, f"stream ended before a {kind} event"
        if event.get("event") == kind:
            return event


def test_fresh_connect_sends_ready_with_the_trip_position(
    as_user: UserClientFactory, planned: Planned
) -> None:
    with stream(as_user("cai"), planned.trip_id) as events:
        assert events.response.status_code == 200
        assert events.response.headers["content-type"].startswith("text/event-stream")
        assert events.response.headers["cache-control"] == "no-cache"
        assert events.response.headers["x-accel-buffering"] == "no"
        ready = events.next()

    assert ready["event"] == "ready"
    assert int(ready["id"]) == latest_event_id(planned.trip_id)
    assert ready["data"] == {"latest_id": latest_event_id(planned.trip_id)}


def test_change_by_another_member_is_delivered(
    as_user: UserClientFactory, planned: Planned
) -> None:
    with stream(as_user("cai"), planned.trip_id) as events:
        ready = events.next()
        _, version = add_item(as_user("ben"), planned.trip_id, TRAM, planned.version)
        change = events.next()

    assert change["event"] == "itinerary"
    assert int(change["id"]) > int(ready["id"])
    assert change["data"]["kind"] == "itinerary"
    assert change["data"]["ref_id"] == str(version)


def test_booking_and_document_changes_are_delivered(
    as_user: UserClientFactory, planned: Planned
) -> None:
    ben = as_user("ben")
    with stream(as_user("cai"), planned.trip_id) as events:
        events.next()
        booked = book_reviewed(ben, planned.trip_id, planned.item_id).json()
        booking = next_of(events, "booking")
        document = ben.post(f"/trips/{planned.trip_id}/documents").json()
        doc_event = next_of(events, "document")

    assert booking["data"]["ref_id"] == booked["id"]
    assert doc_event["data"]["ref_id"] == document["id"]


def test_resume_with_last_event_id_delivers_missed_events_in_order(
    as_user: UserClientFactory, planned: Planned
) -> None:
    with stream(as_user("cai"), planned.trip_id) as events:
        position = events.next()["id"]
    ben = as_user("ben")
    tram_id, version = add_item(ben, planned.trip_id, TRAM, planned.version)
    reordered = ben.put(
        f"/trips/{planned.trip_id}/itinerary/order",
        json={"expected_version": version, "item_ids": [tram_id, planned.item_id]},
    )
    assert reordered.status_code == 200

    with stream(as_user("cai"), planned.trip_id, last_event_id=position) as events:
        first, second = events.next(), events.next()

    assert (first["event"], first["data"]["ref_id"]) == ("itinerary", str(version))
    assert (second["event"], second["data"]["ref_id"]) == ("itinerary", str(version + 1))
    assert int(position) < int(first["id"]) < int(second["id"])


def test_last_event_id_beyond_the_trip_position_sends_ready(
    as_user: UserClientFactory, planned: Planned
) -> None:
    with stream(as_user("cai"), planned.trip_id, last_event_id="999999999999") as events:
        ready = events.next()

    assert ready["event"] == "ready"  # e.g. after a database reset: refetch everything
    assert int(ready["id"]) == latest_event_id(planned.trip_id)


def test_invalid_last_event_id_is_422(as_user: UserClientFactory, planned: Planned) -> None:
    with stream(as_user("cai"), planned.trip_id, last_event_id="not-a-number") as events:
        assert events.response.status_code == 422
        assert events.response.json()["error"]["code"] == "VALIDATION_FAILED"


def test_other_trips_events_are_not_delivered(
    as_user: UserClientFactory, user_ids: dict[str, str], planned: Planned
) -> None:
    other = plan_trip(as_user, user_ids)  # cai is a viewer there too
    ben = as_user("ben")
    with stream(as_user("cai"), planned.trip_id) as events:
        events.next()
        add_item(ben, other.trip_id, TRAM, other.version)
        _, version = add_item(ben, planned.trip_id, TRAM, planned.version)
        change = events.next()

    assert change["data"]["ref_id"] == str(version)
    assert int(change["id"]) > latest_event_id(other.trip_id)  # the other trip's came first


def test_stream_closes_when_member_is_removed(
    as_user: UserClientFactory, user_ids: dict[str, str], planned: Planned
) -> None:
    with stream(as_user("cai"), planned.trip_id) as events:
        events.next()
        removed = as_user("ana").delete(f"/trips/{planned.trip_id}/members/{user_ids['cai']}")
        assert removed.status_code == 204
        revoked = events.next()
        end = events.next()

    assert revoked["event"] == "revoked"
    assert end is END
    with stream(as_user("cai"), planned.trip_id) as again:
        assert again.response.status_code == 404  # EventSource stops reconnecting


@pytest.fixture
def quick_server(app_settings: AppSettings) -> Iterator[str]:
    """A second app with short stream timings (the shared one keeps realistic values)."""
    settings = app_settings.model_copy(
        update={
            "events_poll_seconds": 0.05,
            "events_heartbeat_seconds": 0.3,
            "events_max_stream_seconds": 1.5,
        }
    )
    with LiveServer(create_app(settings)) as server:
        yield server.url


def quick_client(url: str, user_id: str) -> httpx.Client:
    client = httpx.Client(base_url=f"{url}/api", headers=CSRF, timeout=10)
    client.post("/auth/login", json={"user_id": user_id}).raise_for_status()
    return client


def test_heartbeat_comments_keep_an_idle_stream_alive(
    quick_server: str, user_ids: dict[str, str], planned: Planned
) -> None:
    with (
        closing(quick_client(quick_server, user_ids["cai"])) as cai,
        stream(cai, planned.trip_id) as events,
    ):
        events.next()
        heartbeat = events.next(timeout=2, comments=True)

    assert heartbeat == {"comment": "keepalive"}


def test_stream_ends_after_max_duration_and_resumes_without_loss(
    quick_server: str, user_ids: dict[str, str], as_user: UserClientFactory, planned: Planned
) -> None:
    with (
        closing(quick_client(quick_server, user_ids["cai"])) as cai,
        stream(cai, planned.trip_id) as events,
    ):
        ready = events.next()
        assert events.next(timeout=3) is END
        assert ready["retry"] is not None  # tells EventSource how soon to reconnect
        _, version = add_item(as_user("ben"), planned.trip_id, TRAM, planned.version)
        with stream(cai, planned.trip_id, last_event_id=ready["id"]) as resumed:
            change = resumed.next()

    assert change["data"]["ref_id"] == str(version)


def test_an_open_stream_holds_no_database_transaction(
    as_user: UserClientFactory, planned: Planned
) -> None:
    """A stream lasts minutes; it must not keep a transaction (and its locks) open meanwhile.
    Each poll's own short transaction is briefly "idle in transaction" between its two
    statements, so only transactions idle for longer than a poll could take are counted."""
    with stream(as_user("cai"), planned.trip_id) as events:
        events.next()
        assert events.nothing_within(0.5)
        idle = db_rows(
            "SELECT count(*) AS n FROM pg_stat_activity "
            "WHERE datname = current_database() AND state = 'idle in transaction' "
            "AND now() - state_change > interval '300 milliseconds' "
            "AND pid <> pg_backend_pid()"
        )

    assert idle[0]["n"] == 0


def test_stream_stops_polling_once_the_client_disconnects(
    as_user: UserClientFactory, planned: Planned, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An abandoned stream must not keep querying the database until its next write."""
    calls: list[float] = []
    original = service.poll

    def counted(*args: Any) -> Any:
        calls.append(time.monotonic())
        return original(*args)

    monkeypatch.setattr(service, "poll", counted)
    with stream(as_user("cai"), planned.trip_id) as events:
        events.next()
        assert events.nothing_within(0.5)
    closed = time.monotonic()
    time.sleep(1.0)

    assert calls, "the stream never polled"
    assert [t for t in calls if t > closed + 0.5] == []
