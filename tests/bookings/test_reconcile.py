"""US-08: uncertain outcomes are reconciled through the contract, never guessed.

The sweep is called directly (deterministic); faults come from the real mock's /_control."""

import threading
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.bookings import service
from app.bookings.schemas import BookingRequestIn
from app.config import Settings as AppSettings
from app.db import make_engine, make_session_factory
from app.providers.client import ProviderClient
from app.providers.deps import make_provider_client
from app.worker import Worker, run_sweep
from tests.provider_mock.helpers import bookings_in_mock
from tests.support.app_server import APP_TEST_DATABASE_URL, UserClientFactory
from tests.support.bookings import (
    HOTEL,
    TRAM,
    Planned,
    add_item,
    attempts,
    book_reviewed,
    db_rows,
    plan_trip,
    review,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def settings(app_settings: AppSettings) -> AppSettings:
    """Sweep settings: no backoff (each sweep re-checks at once) and 3 checks before giving up."""
    return app_settings.model_copy(
        update={
            "booking_retry_base_seconds": 0.0,
            "booking_retry_max_seconds": 0.0,
            "booking_max_checks": 3,
        }
    )


@pytest.fixture
def sessions(migrated_app_db: str) -> Iterator[sessionmaker[Session]]:
    engine = make_engine(APP_TEST_DATABASE_URL)
    yield make_session_factory(engine)
    engine.dispose()


@pytest.fixture
def provider(settings: AppSettings) -> Iterator[ProviderClient]:
    with make_provider_client(settings) as client:
        yield client


@pytest.fixture
def planned(as_user: UserClientFactory, user_ids: dict[str, str], control: httpx.Client) -> Planned:
    return plan_trip(as_user, user_ids)


def sweep(
    sessions: sessionmaker[Session],
    provider: ProviderClient,
    settings: AppSettings,
    *,
    later: timedelta = timedelta(seconds=3),
) -> int:
    """The live app schedules the first follow-up check after its own backoff (2 s); the sweep
    settings here have none after that. 3 s is past that first check and well before a
    `requesting` attempt counts as abandoned (2 x (2 s connect + 1 s read) = 6 s)."""
    return run_sweep(sessions, provider, settings, now=datetime.now(UTC) + later)


def only_attempt(as_user: UserClientFactory, planned: Planned) -> dict[str, Any]:
    [attempt] = attempts(as_user("ben"), planned.trip_id)
    return attempt


def book_with_fault(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client, fault: dict[str, Any]
) -> dict[str, Any]:
    ben = as_user("ben")
    current = review(ben, planned.trip_id, planned.item_id)["current"]
    control.put("/operations/createBooking", json=fault).raise_for_status()
    response = ben.post(
        f"/trips/{planned.trip_id}/itinerary/items/{planned.item_id}/bookings",
        json={
            "expected_offer_revision": current["revision"],
            "expected_price": current["price"],
        },
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


def start_without_calling(
    sessions: sessionmaker[Session],
    settings: AppSettings,
    planned: Planned,
    user_ids: dict[str, str],
) -> uuid.UUID:
    """Simulate the API dying right after committing the attempt (before or during the call)."""
    with sessions() as session:
        revision = db_rows(
            "SELECT revision FROM itinerary_items WHERE id = :id", id=planned.item_id
        )[0]["revision"]
        attempt, created = service._start_attempt(
            session,
            settings,
            uuid.UUID(planned.trip_id),
            uuid.UUID(planned.item_id),
            uuid.UUID(user_ids["ben"]),
            BookingRequestIn.model_validate(
                {
                    "expected_offer_revision": revision,
                    "expected_price": {"amount": "420.00", "currency": "USD"},
                }
            ),
        )
        assert created
        return attempt.id


STALE = timedelta(minutes=5)  # comfortably past 2 x (connect + read timeout)


def test_lost_response_reconciles_to_confirmed(
    as_user: UserClientFactory,
    planned: Planned,
    control: httpx.Client,
    sessions: Any,
    provider: Any,
    settings: Any,
) -> None:
    assert (
        book_with_fault(as_user, planned, control, {"mode": "commit_then_reset", "count": 1})[
            "status"
        ]
        == "unknown"
    )

    assert sweep(sessions, provider, settings) == 1

    attempt = only_attempt(as_user, planned)
    assert attempt["status"] == "confirmed"
    assert attempt["provider_booking_id"] == bookings_in_mock(control)[0]["id"]
    assert [e["status"] for e in attempt["events"]] == ["requesting", "unknown", "confirmed"]
    assert len(bookings_in_mock(control)) == 1


def test_unknown_while_original_still_in_flight_replays_into_the_same_booking(
    as_user: UserClientFactory,
    planned: Planned,
    control: httpx.Client,
    sessions: Any,
    provider: Any,
    settings: Any,
) -> None:
    """The app timed out (1 s) while the provider was still working (1.5 s). By-reference says
    404 (not yet visible: not proof of rejection), so the sweep replays the same key and body,
    which lands on the original booking."""
    book_with_fault(as_user, planned, control, {"mode": "delay", "delayMs": 1500, "count": 1})

    sweep(sessions, provider, settings)

    attempt = only_attempt(as_user, planned)
    assert attempt["status"] == "confirmed"
    assert [e["observation"] for e in attempt["events"]][-1] == "replay_accepted"
    time.sleep(1.0)  # let the delayed original call finish: it must land on the same booking
    [booking] = bookings_in_mock(control)
    assert booking["id"] == attempt["provider_booking_id"]


def test_stale_requesting_is_replayed(
    as_user: UserClientFactory,
    planned: Planned,
    control: httpx.Client,
    sessions: Any,
    provider: Any,
    settings: Any,
    user_ids: dict[str, str],
) -> None:
    start_without_calling(sessions, settings, planned, user_ids)

    assert sweep(sessions, provider, settings) == 0  # may still be in flight: leave it alone
    assert only_attempt(as_user, planned)["status"] == "requesting"
    assert sweep(sessions, provider, settings, later=STALE) == 1

    assert only_attempt(as_user, planned)["status"] == "confirmed"
    assert len(bookings_in_mock(control)) == 1


def test_stale_requesting_adopts_booking_the_provider_accepted(
    as_user: UserClientFactory,
    planned: Planned,
    control: httpx.Client,
    sessions: Any,
    provider: Any,
    settings: Any,
    user_ids: dict[str, str],
    make_client: Any,
) -> None:
    attempt_id = start_without_calling(sessions, settings, planned, user_ids)
    [row] = db_rows(
        "SELECT idempotency_key, request_body FROM booking_attempts WHERE id = :id", id=attempt_id
    )
    raw = make_client()  # the call the dying API made: the provider accepted it
    accepted = raw.post(
        "/bookings",
        content=row["request_body"],
        headers={"Idempotency-Key": row["idempotency_key"], "Content-Type": "application/json"},
    )
    assert accepted.status_code == 201

    sweep(sessions, provider, settings, later=STALE)

    attempt = only_attempt(as_user, planned)
    assert attempt["status"] == "confirmed"
    assert attempt["provider_booking_id"] == accepted.json()["id"]
    assert len(bookings_in_mock(control)) == 1


@pytest.mark.parametrize("resolves_to", ["confirmed", "failed"])
def test_pending_resolves_to_provider_outcome(
    as_user: UserClientFactory,
    planned: Planned,
    control: httpx.Client,
    sessions: Any,
    provider: Any,
    settings: Any,
    resolves_to: str,
) -> None:
    control.put(
        f"/offers/{HOTEL}/outcome",
        json={"status": "pending", "resolvesTo": resolves_to, "pendingSeconds": 60},
    ).raise_for_status()
    assert (
        book_reviewed(as_user("ben"), planned.trip_id, planned.item_id).json()["status"]
        == "pending"
    )

    sweep(sessions, provider, settings)
    assert only_attempt(as_user, planned)["status"] == "pending"
    control.post("/clock/advance", json={"seconds": 61}).raise_for_status()
    sweep(sessions, provider, settings)

    attempt = only_attempt(as_user, planned)
    assert attempt["status"] == resolves_to
    assert (attempt["failure"] is not None) == (resolves_to == "failed")
    assert sweep(sessions, provider, settings) == 0  # nothing left to check


def test_not_accepted_is_retried_with_same_key(
    as_user: UserClientFactory,
    planned: Planned,
    control: httpx.Client,
    sessions: Any,
    provider: Any,
    settings: Any,
) -> None:
    assert (
        book_with_fault(as_user, planned, control, {"mode": "unavailable", "count": 1})["status"]
        == "not_accepted"
    )

    sweep(sessions, provider, settings)

    attempt = only_attempt(as_user, planned)
    assert attempt["status"] == "confirmed"
    assert [e["status"] for e in attempt["events"]] == ["requesting", "not_accepted", "confirmed"]
    assert len(db_rows("SELECT id FROM booking_attempts")) == 1  # same attempt, same key
    assert len(bookings_in_mock(control)) == 1


def test_not_accepted_waits_for_retry_after(
    as_user: UserClientFactory,
    planned: Planned,
    control: httpx.Client,
    sessions: Any,
    provider: Any,
    settings: Any,
) -> None:
    book_with_fault(as_user, planned, control, {"mode": "rate_limit", "retryAfter": 30, "count": 1})

    assert sweep(sessions, provider, settings) == 0
    assert sweep(sessions, provider, settings, later=timedelta(seconds=31)) == 1
    assert only_attempt(as_user, planned)["status"] == "confirmed"


def test_replay_rejected_after_lost_call_proves_nothing_was_booked(
    as_user: UserClientFactory,
    planned: Planned,
    control: httpx.Client,
    sessions: Any,
    provider: Any,
    settings: Any,
    user_ids: dict[str, str],
) -> None:
    start_without_calling(sessions, settings, planned, user_ids)
    control.put(f"/offers/{HOTEL}", json={"price": "455.00"}).raise_for_status()

    sweep(sessions, provider, settings, later=STALE)

    attempt = only_attempt(as_user, planned)
    assert attempt["status"] == "rejected_changed"
    assert attempt["active"] is False
    assert bookings_in_mock(control) == []


def test_unknown_becomes_unresolved_never_failed_and_check_again_resolves_it(
    as_user: UserClientFactory,
    planned: Planned,
    control: httpx.Client,
    sessions: Any,
    provider: Any,
    settings: Any,
) -> None:
    book_with_fault(as_user, planned, control, {"mode": "commit_then_reset", "count": 1})
    control.put(
        "/operations/getBookingByReference", json={"mode": "unavailable"}
    ).raise_for_status()

    statuses = []
    for _ in range(settings.booking_max_checks + 2):
        sweep(sessions, provider, settings)
        statuses.append(only_attempt(as_user, planned)["status"])

    assert statuses[: settings.booking_max_checks - 1] == ["unknown"] * (
        settings.booking_max_checks - 1
    )
    assert statuses[settings.booking_max_checks - 1 :] == ["unresolved"] * 3
    assert "failed" not in statuses and "confirmed" not in statuses
    assert sweep(sessions, provider, settings) == 0  # no more automatic checks

    control.delete("/faults").raise_for_status()
    attempt_id = only_attempt(as_user, planned)["id"]
    checked = as_user("ben").post(f"/trips/{planned.trip_id}/bookings/{attempt_id}/check")

    assert checked.status_code == 200, checked.text
    assert checked.json()["status"] == "confirmed"
    assert len(bookings_in_mock(control)) == 1


def test_check_again_on_a_final_attempt_changes_nothing(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    attempt = book_reviewed(as_user("ben"), planned.trip_id, planned.item_id).json()
    checked = as_user("ben").post(f"/trips/{planned.trip_id}/bookings/{attempt['id']}/check")
    assert checked.status_code == 200
    assert checked.json()["events"] == attempt["events"]


def test_two_sweeps_process_each_attempt_once(
    as_user: UserClientFactory,
    user_ids: dict[str, str],
    control: httpx.Client,
    sessions: Any,
    provider: Any,
    settings: Any,
) -> None:
    planned = plan_trip(as_user, user_ids)
    ben = as_user("ben")
    item_ids, version = [planned.item_id], planned.version
    for offer in [TRAM, "act-lis-fado-p2", "flt-lon-lis-am-p2"]:  # all confirm by default
        item_id, version = add_item(ben, planned.trip_id, offer, version)
        item_ids.append(item_id)
    control.put("/operations/createBooking", json={"mode": "commit_then_reset", "count": 4})
    for item_id in item_ids:
        current = review(ben, planned.trip_id, item_id)["current"]
        ben.post(
            f"/trips/{planned.trip_id}/itinerary/items/{item_id}/bookings",
            json={
                "expected_offer_revision": current["revision"],
                "expected_price": current["price"],
            },
        )
    processed: list[int] = []
    workers = [
        threading.Thread(target=lambda: processed.append(sweep(sessions, provider, settings)))
        for _ in range(2)
    ]
    for w in workers:
        w.start()
    for w in workers:
        w.join()

    assert sum(processed) == 4
    rows = attempts(ben, planned.trip_id)
    assert [len(a["events"]) for a in rows] == [3, 3, 3, 3]  # requesting, unknown, confirmed
    assert {a["status"] for a in rows} == {"confirmed"}
    assert len(bookings_in_mock(control)) == 4


def test_worker_loop_stops_when_asked(sessions: Any, provider: Any, settings: Any) -> None:
    worker = Worker(sessions, provider, settings, poll_seconds=0.05)
    thread = threading.Thread(target=worker.run_forever)
    thread.start()
    worker.stop()
    thread.join(timeout=2)
    assert not thread.is_alive()
