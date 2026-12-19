"""Booking use cases.

Order of every request: (A) lock the itinerary item, refuse a second active attempt, insert the
attempt with its key, reference and exact body, and commit; (B) call the provider outside any
transaction; (C) record what the provider said as a new event and schedule any follow-up check.
"""

import logging
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.bookings.models import BookingAttempt, BookingEvent, BookingWork
from app.bookings.schemas import (
    AttemptOut,
    BookingRequestIn,
    Change,
    CurrentTermsOut,
    EventOut,
    FailureOut,
    QuoteOut,
    ReviewOut,
)
from app.bookings.transitions import ACTIVE, MEANING, NEXT_STEPS, Observation, next_status
from app.config import Settings
from app.errors import AppError, not_found
from app.events import service as events
from app.itinerary.models import ItineraryItem
from app.itinerary.schemas import MoneyOut
from app.itinerary.service import fetch_offer
from app.providers.client import ProviderClient, encode_booking_request
from app.providers.outcomes import (
    BookingAccepted,
    BookingNotAccepted,
    BookingRejected,
    BookingRequestError,
    CreateOutcome,
)
from app.providers.schemas import Booking
from app.trips.models import Trip

log = logging.getLogger("app.bookings")
REJECTION_KIND = {
    "OFFER_CHANGED": "rejected_changed",
    "OFFER_UNAVAILABLE": "rejected_unavailable",
    "NOT_FOUND": "rejected_unavailable",
    "IDEMPOTENCY_CONFLICT": "conflict",
    "REFERENCE_CONFLICT": "conflict",
}


def _now() -> datetime:
    return datetime.now(UTC)


def _money(value: Decimal) -> MoneyOut:
    return MoneyOut(amount=f"{value:.2f}")


# --- Reading ------------------------------------------------------------------------------


def _events_by_attempt(
    session: Session, attempt_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[BookingEvent]]:
    rows = session.scalars(
        select(BookingEvent)
        .where(BookingEvent.attempt_id.in_(attempt_ids))
        .order_by(BookingEvent.attempt_id, BookingEvent.id)
    )
    grouped: dict[uuid.UUID, list[BookingEvent]] = defaultdict(list)
    for event in rows:
        grouped[event.attempt_id].append(event)
    return grouped


def current_status(session: Session, attempt_id: uuid.UUID) -> str:
    status = session.scalar(
        select(BookingEvent.status)
        .where(BookingEvent.attempt_id == attempt_id)
        .order_by(BookingEvent.id.desc())
        .limit(1)
    )
    assert status is not None  # every attempt is inserted with its first event
    return status


def _attempt_view(attempt: BookingAttempt, history: list[BookingEvent]) -> AttemptOut:
    latest = history[-1]
    accepted = [e for e in history if e.provider_booking is not None]
    failed = [e for e in history if e.failure_code is not None]
    booked_price = attempt.expected_price
    if accepted:
        booked_price = Decimal(accepted[-1].provider_booking["offer"]["price"]["amount"])  # type: ignore[index]
    return AttemptOut(
        id=attempt.id,
        trip_id=attempt.trip_id,
        item_id=attempt.item_id,
        item_title=attempt.item_title,
        offer_id=attempt.offer_id,
        client_reference=attempt.client_reference,
        status=latest.status,
        meaning=MEANING[latest.status],
        next_steps=NEXT_STEPS[latest.status],
        active=latest.status in ACTIVE,
        expected_revision=attempt.expected_revision,
        expected_price=_money(attempt.expected_price),
        booked_price=_money(booked_price),
        provider_booking_id=accepted[-1].provider_booking_id if accepted else None,
        accepted_offer=accepted[0].provider_booking["offer"] if accepted else None,  # type: ignore[index]
        failure=(
            FailureOut(code=failed[-1].failure_code, message=failed[-1].failure_message or "")
            if failed and latest.status == "failed"
            else None
        ),
        requested_by=attempt.requested_by,
        created_at=attempt.created_at,
        updated_at=latest.created_at,
        events=[
            EventOut(
                status=e.status,
                observation=e.observation,
                at=e.created_at,
                http_status=e.http_status,
                provider_request_id=e.provider_request_id,
                detail=e.detail,
            )
            for e in history
        ],
    )


def attempt_views(session: Session, attempts: Sequence[BookingAttempt]) -> list[AttemptOut]:
    history = _events_by_attempt(session, [a.id for a in attempts])
    return [_attempt_view(a, history[a.id]) for a in attempts]


def list_attempts(session: Session, trip_id: uuid.UUID) -> list[AttemptOut]:
    attempts = session.scalars(
        select(BookingAttempt)
        .where(BookingAttempt.trip_id == trip_id)
        .order_by(BookingAttempt.created_at)
    ).all()
    return attempt_views(session, attempts)


def get_attempt(session: Session, trip_id: uuid.UUID, attempt_id: uuid.UUID) -> AttemptOut:
    attempt = session.get(BookingAttempt, attempt_id)
    if attempt is None or attempt.trip_id != trip_id:
        raise not_found("Booking")
    return attempt_views(session, [attempt])[0]


def active_attempt(session: Session, item_id: uuid.UUID) -> BookingAttempt | None:
    for attempt in session.scalars(
        select(BookingAttempt)
        .where(BookingAttempt.item_id == item_id)
        .order_by(BookingAttempt.created_at.desc())
    ):
        if current_status(session, attempt.id) in ACTIVE:
            return attempt
    return None


def _item(session: Session, trip_id: uuid.UUID, item_id: uuid.UUID, lock: bool) -> ItineraryItem:
    query = select(ItineraryItem).where(
        ItineraryItem.id == item_id, ItineraryItem.trip_id == trip_id
    )
    item = session.scalar(query.with_for_update() if lock else query)
    if item is None:
        raise not_found("Itinerary item")
    return item


# --- Review --------------------------------------------------------------------------------


def review(
    session: Session, provider: ProviderClient, trip_id: uuid.UUID, item_id: uuid.UUID
) -> ReviewOut:
    item = _item(session, trip_id, item_id, lock=False)
    travelers = session.get_one(Trip, trip_id).travelers
    quoted = QuoteOut(
        revision=item.revision, price=_money(item.price), valid_until=item.valid_until
    )
    starts_at, ends_at, quoted_travelers = item.starts_at, item.ends_at, item.travelers
    session.rollback()  # no transaction is held across the provider call

    offer = fetch_offer(provider, item.offer_id).offer
    changes: list[Change] = []
    if offer.price.amount != quoted.price_decimal():
        changes.append("price")
    if (offer.starts_at, offer.ends_at) != (starts_at, ends_at):
        changes.append("schedule")
    if offer.travelers != quoted_travelers:
        changes.append("travelers")
    if not offer.available:
        changes.append("availability")
    existing = active_attempt(session, item_id)
    session.rollback()
    travelers_match = offer.travelers == travelers
    return ReviewOut(
        item_id=item_id,
        offer_id=offer.id,
        quoted=quoted,
        current=CurrentTermsOut(
            revision=offer.revision,
            price=_money(offer.price.amount),
            valid_until=offer.valid_until,
            available=offer.available,
            starts_at=offer.starts_at,
            ends_at=offer.ends_at,
            travelers=offer.travelers,
        ),
        changes=changes,
        needs_confirmation=bool(changes),
        travelers_match=travelers_match,
        bookable=offer.available and travelers_match and existing is None,
        active_attempt=attempt_views(session, [existing])[0] if existing else None,
    )


# --- Request -------------------------------------------------------------------------------


def _start_attempt(
    session: Session,
    settings: Settings,
    trip_id: uuid.UUID,
    item_id: uuid.UUID,
    user_id: uuid.UUID,
    terms: BookingRequestIn,
) -> tuple[BookingAttempt, bool]:
    """Transaction A. Returns (attempt, created). The item row lock serializes requests for
    the same item, so at most one active attempt exists per item."""
    item = _item(session, trip_id, item_id, lock=True)
    existing = active_attempt(session, item_id)
    if existing is not None:
        session.commit()
        return existing, False
    travelers = session.get_one(Trip, trip_id).travelers
    if item.travelers != travelers:
        session.rollback()
        raise AppError(
            422,
            "TRAVELERS_MISMATCH",
            f"This option is for {item.travelers} travelers; the trip has {travelers}. "
            "Choose an option for the current party size.",
        )
    now = _now()
    attempt_id = uuid.uuid4()
    reference = f"tp-{attempt_id}"
    price = Decimal(terms.expected_price.amount)
    attempt = BookingAttempt(
        id=attempt_id,
        trip_id=trip_id,
        item_id=item_id,
        item_title=item.title,
        offer_id=item.offer_id,
        client_reference=reference,
        idempotency_key=f"tp-key-{uuid.uuid4()}",
        request_body=encode_booking_request(
            client_reference=reference,
            offer_id=item.offer_id,
            expected_revision=terms.expected_offer_revision,
            expected_price=price,
        ),
        expected_revision=terms.expected_offer_revision,
        expected_price=price,
        requested_by=user_id,
        created_at=now,
    )
    session.add(attempt)
    session.flush()
    session.add(
        BookingEvent(
            attempt_id=attempt_id, status="requesting", observation="created", created_at=now
        )
    )
    # If the caller dies mid-call, the sweep finds this attempt once it is clearly abandoned.
    session.add(
        BookingWork(
            attempt_id=attempt_id,
            next_check_at=now + timedelta(seconds=settings.booking_stale_after_seconds),
            checks=0,
        )
    )
    events.record(session, trip_id, "booking", str(attempt_id), now)
    session.commit()
    return attempt, True


def request_booking(
    session: Session,
    provider: ProviderClient,
    settings: Settings,
    trip_id: uuid.UUID,
    item_id: uuid.UUID,
    user_id: uuid.UUID,
    terms: BookingRequestIn,
) -> tuple[AttemptOut, bool]:
    attempt, created = _start_attempt(session, settings, trip_id, item_id, user_id, terms)
    if created:
        key, body, attempt_id = attempt.idempotency_key, attempt.request_body, attempt.id
        outcome = provider.create_booking(key, body)  # (B) outside any transaction
        record_outcome(session, settings, attempt_id, outcome)  # (C)
    return get_attempt(session, trip_id, attempt.id), created


# --- Recording what the provider said ------------------------------------------------------


@dataclass(frozen=True)
class Seen:
    """One answer (or non-answer) from the provider, ready to be recorded."""

    observation: Observation
    label: str  # how it was learned, e.g. "accepted", "lookup_accepted", "replay_unknown"
    event: BookingEvent
    retry_after: int | None = None


def observe_create(outcome: CreateOutcome, label_prefix: str = "") -> Seen:
    """Translate a createBooking outcome into an observation plus the event fields."""
    event = BookingEvent(http_status=getattr(outcome, "http_status", None))
    retry_after = None
    if isinstance(outcome, BookingAccepted):
        seen = observe_booking(outcome.booking, outcome.raw, outcome.http_status, "")
        return Seen(seen.observation, label_prefix + "accepted", seen.event)
    event.provider_request_id = getattr(outcome, "request_id", None)
    if isinstance(outcome, BookingRejected):
        event.detail = f"{outcome.code}: {outcome.message}"
        observation = Observation(REJECTION_KIND[outcome.code])  # type: ignore[arg-type]
    elif isinstance(outcome, BookingNotAccepted):
        retry_after = outcome.retry_after
        event.detail = f"retry after {retry_after}s" if retry_after else None
        observation = Observation("not_accepted")
    elif isinstance(outcome, BookingRequestError):
        event.detail = f"HTTP {outcome.http_status} {outcome.code or ''}".strip()
        observation = Observation("request_error")
    else:
        event.detail = outcome.detail
        observation = Observation("unknown")
    return Seen(observation, label_prefix + observation.kind, event, retry_after)


def observe_booking(booking: Booking, raw: dict[str, Any], http_status: int, label: str) -> Seen:
    """A provider Booking we read (create response, lookup by reference or by id)."""
    event = BookingEvent(
        http_status=http_status,
        provider_booking=raw,
        provider_booking_id=booking.id,
    )
    if booking.failure is not None:
        event.failure_code, event.failure_message = booking.failure.code, booking.failure.message
    return Seen(Observation("accepted", booking.status), label, event)


def backoff(settings: Settings, checks: int) -> timedelta:
    seconds = min(
        settings.booking_retry_base_seconds * 2**checks, settings.booking_retry_max_seconds
    )
    return timedelta(seconds=seconds)


def record_outcome(
    session: Session, settings: Settings, attempt_id: uuid.UUID, outcome: CreateOutcome
) -> str:
    """Transaction C of a booking request: record the provider's answer to the first call."""
    return apply(session, settings, attempt_id, observe_create(outcome), _now(), counted=False)


def apply(
    session: Session,
    settings: Settings,
    attempt_id: uuid.UUID,
    seen: Seen,
    now: datetime,
    *,
    counted: bool,
) -> str:
    """Append what was seen as a new event and decide when to look again, in one transaction.

    `counted` checks (the sweep's) count towards booking_max_checks: an attempt still uncertain
    after that many becomes `unresolved`, and a `not_accepted` one stops being retried
    automatically. Returns the attempt's status afterwards."""
    work = session.scalar(
        select(BookingWork).where(BookingWork.attempt_id == attempt_id).with_for_update()
    )
    before = current_status(session, attempt_id)
    after = next_status(before, seen.observation)
    checks = (work.checks if work else 0) + (1 if counted else 0)
    exhausted = counted and checks >= settings.booking_max_checks
    if exhausted and after in ("requesting", "unknown"):
        after = "unresolved"
    if seen.observation.kind == "conflict":
        log.error(
            "booking %s got %s: app bug or earlier acceptance; adopting",
            attempt_id,
            seen.event.detail,
        )
    event = seen.event
    event.attempt_id, event.status, event.observation, event.created_at = (
        attempt_id,
        after,
        seen.label,
        now,
    )
    session.add(event)
    keeps_checking = after in ("pending", "unknown") or (after == "not_accepted" and not exhausted)
    if not keeps_checking:
        session.execute(delete(BookingWork).where(BookingWork.attempt_id == attempt_id))
    else:
        delay = timedelta(0) if seen.observation.kind == "conflict" else backoff(settings, checks)
        if seen.retry_after:
            delay = max(delay, timedelta(seconds=seen.retry_after))
        if work is None:
            session.add(
                BookingWork(attempt_id=attempt_id, next_check_at=now + delay, checks=checks)
            )
        else:
            work.next_check_at, work.checks, work.leased_until = now + delay, checks, None
    if after != before:
        trip_id = session.get_one(BookingAttempt, attempt_id).trip_id
        events.record(session, trip_id, "booking", str(attempt_id), now)
    session.commit()
    return after


def check_now(
    session: Session,
    provider: ProviderClient,
    settings: Settings,
    trip_id: uuid.UUID,
    attempt_id: uuid.UUID,
) -> AttemptOut:
    """'Check again': reconcile one attempt immediately (does not count towards the limit)."""
    from app.bookings.reconcile import check_attempt  # reconcile builds on this module

    get_attempt(session, trip_id, attempt_id)  # 404 unless it belongs to this trip
    session.rollback()
    check_attempt(session, provider, settings, attempt_id, _now(), counted=False)
    return get_attempt(session, trip_id, attempt_id)
