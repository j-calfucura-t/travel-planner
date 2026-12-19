"""ORM tables of the provider mock. Created with metadata.create_all (see ADR)."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from provider_mock.db import Base


class OfferRow(Base):
    """One quotable offer: a catalog fixture priced for a specific party size."""

    __tablename__ = "offers"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    fixture_id: Mapped[str] = mapped_column(String(128))
    provider_id: Mapped[str] = mapped_column(String(128))
    category: Mapped[str] = mapped_column(String(32))
    travelers: Mapped[int] = mapped_column(Integer)
    title: Mapped[str]
    description: Mapped[str]
    destination: Mapped[str]
    origin: Mapped[str | None]
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    starts_offset_minutes: Mapped[int] = mapped_column(Integer)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_offset_minutes: Mapped[int] = mapped_column(Integer)
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    revision_no: Mapped[int] = mapped_column(Integer)
    available: Mapped[bool]
    inventory: Mapped[int] = mapped_column(Integer)
    valid_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    restrictions: Mapped[list[str]] = mapped_column(JSONB)
    # Outcome applied to new bookings of this offer (fixture default, overridable via /_control).
    outcome_status: Mapped[str] = mapped_column(String(16))  # confirmed | failed | pending
    outcome_resolves_to: Mapped[str | None] = mapped_column(String(16))  # when pending
    outcome_pending_seconds: Mapped[int] = mapped_column(Integer, default=0)
    outcome_failure_code: Mapped[str | None]
    outcome_failure_message: Mapped[str | None]

    @property
    def revision(self) -> str:
        return f"q-{self.id}-v{self.revision_no}"


class BookingRow(Base):
    """An accepted booking. offer_snapshot is written once at acceptance and never updated."""

    __tablename__ = "bookings"
    __table_args__ = (UniqueConstraint("caller", "client_reference"),)

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    caller: Mapped[str] = mapped_column(String(128))
    client_reference: Mapped[str] = mapped_column(String(128))
    offer_id: Mapped[str] = mapped_column(String(128))
    offer_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16))
    failure: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Scheduled resolution of a pending booking; applied lazily on read.
    resolve_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    final_status: Mapped[str | None] = mapped_column(String(16))
    final_failure: Mapped[dict[str, str] | None] = mapped_column(JSONB)


class IdempotencyKeyRow(Base):
    """Key -> accepted booking, per caller. Never purged (retention >= 7 days)."""

    __tablename__ = "idempotency_keys"

    caller: Mapped[str] = mapped_column(String(128), primary_key=True)
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    booking_id: Mapped[str] = mapped_column(ForeignKey("bookings.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ClockRow(Base):
    """Single row. Mock time = frozen_at if set, else real UTC time + offset."""

    __tablename__ = "clock"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    offset_us: Mapped[int] = mapped_column(BigInteger, default=0)
    frozen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SupplierFaultRow(Base):
    __tablename__ = "supplier_faults"

    provider_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    mode: Mapped[str] = mapped_column(String(32))  # ok | fail | rate_limit | slow
    delay_ms: Mapped[int] = mapped_column(Integer, default=0)
    retry_after: Mapped[int] = mapped_column(Integer, default=1)
    remaining: Mapped[int | None] = mapped_column(Integer)  # None = until cleared


class OperationFaultRow(Base):
    __tablename__ = "operation_faults"

    operation: Mapped[str] = mapped_column(String(64), primary_key=True)
    # unavailable | rate_limit | delay | commit_then_hang | commit_then_reset
    mode: Mapped[str] = mapped_column(String(32))
    delay_ms: Mapped[int] = mapped_column(Integer, default=0)
    retry_after: Mapped[int] = mapped_column(Integer, default=1)
    remaining: Mapped[int | None] = mapped_column(Integer)
