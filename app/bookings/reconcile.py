"""Reconciliation: ask the provider what really happened to attempts that are not final.

- pending          -> GET /bookings/{id}
- requesting (abandoned), unknown, unresolved
                   -> GET /bookings/by-reference/{ref} first (references never expire; keys may)
                      found: adopt it. 404 (not visible yet, never proof of rejection):
                      replay POST with the same key and identical body.
- not_accepted     -> replay POST with the same key and identical body.

The provider calls happen outside any transaction; the result is applied with service.apply.
"""

import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from app.bookings import service
from app.bookings.models import BookingAttempt, BookingEvent, BookingWork
from app.bookings.transitions import FINAL, Observation
from app.config import Settings
from app.providers.client import ProviderClient
from app.providers.errors import ProviderNotFound, ProviderUnavailable

log = logging.getLogger("app.bookings")


def claim_due(session: Session, now: datetime, lease: timedelta, limit: int) -> list[uuid.UUID]:
    """Lease up to `limit` due attempts. SKIP LOCKED + lease: concurrent sweeps never share one."""
    due = (
        select(BookingWork.attempt_id)
        .where(
            BookingWork.next_check_at <= now,
            or_(BookingWork.leased_until.is_(None), BookingWork.leased_until < now),
        )
        .order_by(BookingWork.next_check_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    claimed = session.scalars(
        update(BookingWork)
        .where(and_(BookingWork.attempt_id.in_(due.scalar_subquery())))
        .values(leased_until=now + lease)
        .returning(BookingWork.attempt_id)
    ).all()
    session.commit()
    return list(claimed)


def _latest_booking_id(session: Session, attempt_id: uuid.UUID) -> str | None:
    return session.scalar(
        select(BookingEvent.provider_booking_id)
        .where(BookingEvent.attempt_id == attempt_id, BookingEvent.provider_booking_id.is_not(None))
        .order_by(BookingEvent.id.desc())
        .limit(1)
    )


def _failed_lookup(label: str, exc: Exception) -> service.Seen:
    return service.Seen(
        Observation("unknown"), label, BookingEvent(detail=f"{type(exc).__name__}: {exc}")
    )


def _replay(provider: ProviderClient, attempt: BookingAttempt) -> service.Seen:
    outcome = provider.create_booking(attempt.idempotency_key, attempt.request_body)
    return service.observe_create(outcome, label_prefix="replay_")


def _ask_provider(
    provider: ProviderClient, attempt: BookingAttempt, status: str, booking_id: str | None
) -> service.Seen:
    if status == "pending" and booking_id is not None:
        try:
            result = provider.get_booking(booking_id)
        except (ProviderNotFound, ProviderUnavailable) as exc:
            return _failed_lookup("poll_failed", exc)
        return service.observe_booking(result.booking, result.raw, 200, "poll_accepted")
    if status == "not_accepted":
        return _replay(provider, attempt)
    try:
        found = provider.get_booking_by_reference(attempt.client_reference)
    except ProviderNotFound:
        return _replay(provider, attempt)
    except ProviderUnavailable as exc:
        return _failed_lookup("lookup_failed", exc)
    return service.observe_booking(found.booking, found.raw, 200, "lookup_accepted")


def check_attempt(
    session: Session,
    provider: ProviderClient,
    settings: Settings,
    attempt_id: uuid.UUID,
    now: datetime,
    *,
    counted: bool,
) -> str:
    """Reconcile one attempt now. Final attempts are left untouched."""
    attempt = session.get_one(BookingAttempt, attempt_id)
    status = service.current_status(session, attempt_id)
    booking_id = _latest_booking_id(session, attempt_id)
    if status in FINAL:
        session.query(BookingWork).filter(BookingWork.attempt_id == attempt_id).delete()
        session.commit()
        return status
    session.rollback()  # no transaction is held across provider calls
    seen = _ask_provider(provider, attempt, status, booking_id)
    return service.apply(session, settings, attempt_id, seen, now, counted=counted)
