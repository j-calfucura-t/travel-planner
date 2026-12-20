"""US-07/US-08: review current terms, commit the attempt before calling the provider,
one attempt per item, and an honest status for every provider answer."""

import threading
import time
from collections import Counter

import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.provider_mock.helpers import bookings_in_mock, run_concurrently
from tests.support.app_server import APP_TEST_DATABASE_URL, UserClientFactory
from tests.support.bookings import (
    HOTEL,
    Planned,
    attempts,
    book_reviewed,
    db_rows,
    plan_trip,
    request_booking,
    review,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def planned(as_user: UserClientFactory, user_ids: dict[str, str], control: httpx.Client) -> Planned:
    return plan_trip(as_user, user_ids)


def test_review_shows_current_terms_without_changes(
    as_user: UserClientFactory, planned: Planned
) -> None:
    body = review(as_user("ben"), planned.trip_id, planned.item_id)

    assert body["current"]["price"] == {"amount": "420.00", "currency": "USD"}
    assert body["changes"] == []
    assert body["needs_confirmation"] is False
    assert body["bookable"] is True
    assert body["active_attempt"] is None


def test_review_flags_price_change(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    control.put(f"/offers/{HOTEL}", json={"price": "455.00"}).raise_for_status()

    body = review(as_user("ben"), planned.trip_id, planned.item_id)

    assert body["changes"] == ["price"]
    assert body["needs_confirmation"] is True
    assert body["quoted"]["price"]["amount"] == "420.00"
    assert body["current"]["price"]["amount"] == "455.00"


def test_review_only_validity_changed_needs_no_confirmation(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    control.put(f"/offers/{HOTEL}", json={"validForSeconds": 3600}).raise_for_status()

    body = review(as_user("ben"), planned.trip_id, planned.item_id)

    assert body["current"]["revision"] != body["quoted"]["revision"]
    assert body["changes"] == []
    assert body["needs_confirmation"] is False


def test_confirmed_booking_keeps_accepted_snapshot_and_price(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    ben = as_user("ben")
    response = book_reviewed(ben, planned.trip_id, planned.item_id)
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "confirmed"

    control.put(f"/offers/{HOTEL}", json={"price": "999.00"}).raise_for_status()
    [attempt] = attempts(as_user("cai"), planned.trip_id)  # viewers can see bookings

    assert attempt["status"] == "confirmed"
    assert attempt["booked_price"] == {"amount": "420.00", "currency": "USD"}
    assert attempt["accepted_offer"]["price"] == {"amount": "420.00", "currency": "USD"}
    assert attempt["provider_booking_id"]
    assert [e["status"] for e in attempt["events"]] == ["requesting", "confirmed"]


def test_attempt_is_committed_before_provider_call(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    current = review(as_user("ben"), planned.trip_id, planned.item_id)["current"]
    control.put("/operations/createBooking", json={"mode": "delay", "delayMs": 800, "count": 1})
    result: dict[str, httpx.Response] = {}

    def book() -> None:
        result["response"] = request_booking(
            as_user("ben"), planned.trip_id, planned.item_id, current["revision"], "420.00"
        )

    worker = threading.Thread(target=book)
    worker.start()
    seen_in_flight: list[dict[str, object]] = []
    deadline = time.monotonic() + 0.7
    while not seen_in_flight and time.monotonic() < deadline:
        seen_in_flight = db_rows(
            "SELECT a.client_reference, a.idempotency_key, a.request_body, e.status "
            "FROM booking_attempts a JOIN booking_events e ON e.attempt_id = a.id"
        )
        time.sleep(0.02)
    in_flight = worker.is_alive()
    worker.join()

    assert seen_in_flight, "no committed attempt while the provider call was in flight"
    assert in_flight
    assert seen_in_flight[0]["status"] == "requesting"
    assert seen_in_flight[0]["client_reference"] in str(seen_in_flight[0]["request_body"])
    assert result["response"].json()["status"] == "confirmed"


def test_concurrent_requests_same_item_one_attempt_one_provider_booking(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    current = review(as_user("ben"), planned.trip_id, planned.item_id)["current"]
    clients = [as_user("ben" if i % 2 else "ana") for i in range(6)]

    responses = run_concurrently(
        6,
        lambda i: request_booking(
            clients[i], planned.trip_id, planned.item_id, current["revision"], "420.00"
        ),
    )

    assert Counter(r.status_code for r in responses) == {201: 1, 200: 5}
    assert len({r.json()["id"] for r in responses}) == 1
    assert len(bookings_in_mock(control)) == 1
    assert len(attempts(clients[0], planned.trip_id)) == 1


def test_second_request_returns_existing_attempt(
    as_user: UserClientFactory, planned: Planned
) -> None:
    ben = as_user("ben")
    first = book_reviewed(ben, planned.trip_id, planned.item_id)
    second = book_reviewed(ben, planned.trip_id, planned.item_id)

    assert (first.status_code, second.status_code) == (201, 200)
    assert second.json()["id"] == first.json()["id"]
    assert (
        review(ben, planned.trip_id, planned.item_id)["active_attempt"]["id"] == first.json()["id"]
    )


def test_changed_offer_is_rejected_and_review_shows_new_terms(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    ben = as_user("ben")
    shown = review(ben, planned.trip_id, planned.item_id)["current"]
    control.put(f"/offers/{HOTEL}", json={"price": "455.00"}).raise_for_status()

    rejected = request_booking(ben, planned.trip_id, planned.item_id, shown["revision"], "420.00")

    assert rejected.status_code == 201
    assert rejected.json()["status"] == "rejected_changed"
    assert rejected.json()["next_steps"]
    again = review(ben, planned.trip_id, planned.item_id)
    assert again["needs_confirmation"] is True
    assert again["current"]["price"]["amount"] == "455.00"


def test_rejected_attempt_allows_new_intent_with_new_key(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    ben = as_user("ben")
    shown = review(ben, planned.trip_id, planned.item_id)["current"]
    control.put(f"/offers/{HOTEL}", json={"price": "455.00"}).raise_for_status()
    request_booking(ben, planned.trip_id, planned.item_id, shown["revision"], "420.00")

    second = book_reviewed(ben, planned.trip_id, planned.item_id)

    assert second.status_code == 201
    assert second.json()["status"] == "confirmed"
    assert second.json()["booked_price"]["amount"] == "455.00"
    keys = db_rows("SELECT client_reference, idempotency_key FROM booking_attempts")
    assert (
        len({k["client_reference"] for k in keys}) == len({k["idempotency_key"] for k in keys}) == 2
    )


def test_unavailable_offer_is_rejected(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    ben = as_user("ben")
    shown = review(ben, planned.trip_id, planned.item_id)["current"]
    control.put(f"/offers/{HOTEL}", json={"available": False}).raise_for_status()

    response = request_booking(ben, planned.trip_id, planned.item_id, shown["revision"], "420.00")

    assert response.json()["status"] == "rejected_unavailable"
    assert review(ben, planned.trip_id, planned.item_id)["bookable"] is False


def test_provider_503_is_not_accepted_not_unknown(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    ben = as_user("ben")
    shown = review(ben, planned.trip_id, planned.item_id)["current"]
    control.put("/operations/createBooking", json={"mode": "unavailable", "count": 1})

    response = request_booking(ben, planned.trip_id, planned.item_id, shown["revision"], "420.00")

    assert response.json()["status"] == "not_accepted"
    assert bookings_in_mock(control) == []


def test_lost_response_is_unknown_never_confirmed(
    as_user: UserClientFactory, planned: Planned, control: httpx.Client
) -> None:
    ben = as_user("ben")
    shown = review(ben, planned.trip_id, planned.item_id)["current"]
    control.put("/operations/createBooking", json={"mode": "commit_then_reset", "count": 1})

    response = request_booking(ben, planned.trip_id, planned.item_id, shown["revision"], "420.00")

    assert response.json()["status"] == "unknown"
    assert len(bookings_in_mock(control)) == 1  # the provider booked it; we do not know yet
    [attempt] = attempts(ben, planned.trip_id)
    assert attempt["status"] == "unknown"
    assert attempt["provider_booking_id"] is None


def test_wrong_party_size_cannot_be_booked(as_user: UserClientFactory, planned: Planned) -> None:
    ana = as_user("ana")
    changed = ana.patch(
        f"/trips/{planned.trip_id}", json={"expected_version": planned.version, "travelers": 3}
    )
    assert changed.status_code == 200, changed.text

    response = book_reviewed(as_user("ben"), planned.trip_id, planned.item_id)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "TRAVELERS_MISMATCH"
    assert db_rows("SELECT id FROM booking_attempts") == []


def test_booking_an_item_of_another_trip_is_404(
    as_user: UserClientFactory, user_ids: dict[str, str], planned: Planned
) -> None:
    other = plan_trip(as_user, user_ids)
    response = request_booking(as_user("ben"), planned.trip_id, other.item_id, "r", "420.00")
    assert response.status_code == 404


def test_ids_from_another_trip_are_404_even_for_a_member_of_both(
    as_user: UserClientFactory, user_ids: dict[str, str], planned: Planned
) -> None:
    """ben edits both trips, so only the check that the id belongs to the trip in the path
    stops him reaching trip B's booking or item through trip A's routes."""
    ben = as_user("ben")
    other = plan_trip(as_user, user_ids)
    booked = book_reviewed(ben, other.trip_id, other.item_id)
    assert booked.status_code == 201, booked.text
    attempt_id = booked.json()["id"]
    base = f"/trips/{planned.trip_id}"

    assert ben.get(f"{base}/bookings/{attempt_id}").status_code == 404
    assert ben.post(f"{base}/bookings/{attempt_id}/check").status_code == 404
    assert ben.get(f"{base}/itinerary/items/{other.item_id}/booking-review").status_code == 404
    assert ben.get(f"/trips/{other.trip_id}/bookings/{attempt_id}").status_code == 200


def test_attempts_and_events_reject_update_and_delete(
    as_user: UserClientFactory, planned: Planned
) -> None:
    assert book_reviewed(as_user("ben"), planned.trip_id, planned.item_id).status_code == 201
    engine = create_engine(APP_TEST_DATABASE_URL)
    statements = [
        "UPDATE booking_attempts SET expected_price = 1",
        "DELETE FROM booking_attempts",
        "UPDATE booking_events SET status = 'confirmed'",
        "DELETE FROM booking_events",
    ]
    try:
        for statement in statements:
            with engine.begin() as conn, pytest.raises(DBAPIError, match="append-only"):
                conn.execute(text(statement))
    finally:
        engine.dispose()
