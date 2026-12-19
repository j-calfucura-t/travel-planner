"""Booking facts other modules need (itinerary, budget, checks). Reads only; no provider calls.
Kept apart from bookings.service so the itinerary module can use it without an import cycle."""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bookings.models import BookingAttempt, BookingEvent
from app.bookings.transitions import ACTIVE


@dataclass(frozen=True)
class ItemBooking:
    attempt_id: uuid.UUID
    status: str
    active: bool
    booked_price: Decimal


def booked_price(attempt: BookingAttempt, history: list[BookingEvent]) -> Decimal:
    """The provider's accepted price once it showed us a booking; before that, the price sent."""
    for event in reversed(history):
        if event.provider_booking is not None:
            return Decimal(event.provider_booking["offer"]["price"]["amount"])
    return attempt.expected_price


def history_by_attempt(
    session: Session, attempt_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[BookingEvent]]:
    grouped: dict[uuid.UUID, list[BookingEvent]] = defaultdict(list)
    for event in session.scalars(
        select(BookingEvent)
        .where(BookingEvent.attempt_id.in_(attempt_ids))
        .order_by(BookingEvent.attempt_id, BookingEvent.id)
    ):
        grouped[event.attempt_id].append(event)
    return grouped


def latest_by_item(session: Session, trip_id: uuid.UUID) -> dict[uuid.UUID, ItemBooking]:
    """Each item's most recent attempt (a new one only starts after the previous closed)."""
    attempts = session.scalars(
        select(BookingAttempt)
        .where(BookingAttempt.trip_id == trip_id)
        .order_by(BookingAttempt.created_at)
    ).all()
    history = history_by_attempt(session, [a.id for a in attempts])
    latest: dict[uuid.UUID, ItemBooking] = {}
    for attempt in attempts:
        status = history[attempt.id][-1].status
        latest[attempt.item_id] = ItemBooking(
            attempt_id=attempt.id,
            status=status,
            active=status in ACTIVE,
            booked_price=booked_price(attempt, history[attempt.id]),
        )
    return latest


def has_active_attempt(session: Session, item_id: uuid.UUID) -> bool:
    for attempt_id in session.scalars(
        select(BookingAttempt.id).where(BookingAttempt.item_id == item_id)
    ):
        status = session.scalar(
            select(BookingEvent.status)
            .where(BookingEvent.attempt_id == attempt_id)
            .order_by(BookingEvent.id.desc())
            .limit(1)
        )
        if status in ACTIVE:
            return True
    return False
