"""Booking history. booking_attempts and booking_events are insert-only (database triggers
reject UPDATE and DELETE); an attempt's status is its latest event. booking_work is the only
mutable table: when the next automatic check of an attempt is due."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class BookingAttempt(Base):
    """One booking intent: the exact request sent (and re-sent) to the provider."""

    __tablename__ = "booking_attempts"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    trip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("trips.id"), index=True)
    # No FK: the attempt outlives the itinerary item; title and offer are kept here.
    item_id: Mapped[uuid.UUID] = mapped_column(index=True)
    item_title: Mapped[str] = mapped_column(String)
    offer_id: Mapped[str] = mapped_column(String(128))
    client_reference: Mapped[str] = mapped_column(String(128), unique=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    request_body: Mapped[str] = mapped_column(Text)  # exact bytes sent on every (re)try
    expected_revision: Mapped[str] = mapped_column(String)
    expected_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BookingEvent(Base):
    """Everything learned about an attempt, in order. The latest event's status is current."""

    __tablename__ = "booking_events"
    __table_args__ = (Index("ix_booking_events_attempt_latest", "attempt_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    attempt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("booking_attempts.id"))
    status: Mapped[str] = mapped_column(String(30))
    observation: Mapped[str] = mapped_column(String(30))  # what was seen, e.g. "unknown"
    http_status: Mapped[int | None] = mapped_column(Integer)
    provider_request_id: Mapped[str | None] = mapped_column(String(128))
    provider_booking_id: Mapped[str | None] = mapped_column(String(128))
    provider_booking: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # as received
    failure_code: Mapped[str | None] = mapped_column(String)
    failure_message: Mapped[str | None] = mapped_column(String)
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BookingWork(Base):
    """An attempt that still needs an automatic check. Deleted when none is needed."""

    __tablename__ = "booking_work"

    attempt_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("booking_attempts.id"), primary_key=True
    )
    next_check_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    checks: Mapped[int] = mapped_column(Integer, default=0)
    leased_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
