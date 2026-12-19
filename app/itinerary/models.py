"""Itinerary items: one selected provider offer each, with the quote exactly as fetched."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class ItineraryItem(Base):
    __tablename__ = "itinerary_items"
    __table_args__ = (
        # Deferred so a reorder can permute positions inside one transaction.
        UniqueConstraint(
            "trip_id",
            "position",
            name="uq_itinerary_items_trip_position",
            deferrable=True,
            initially="DEFERRED",
        ),
        CheckConstraint(
            "category IN ('transport','accommodation','activity')",
            name="ck_itinerary_items_category",
        ),
        CheckConstraint("price >= 0", name="ck_itinerary_items_price_nonnegative"),
        CheckConstraint("ends_at > starts_at", name="ck_itinerary_items_ends_after_start"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    trip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    offer_id: Mapped[str] = mapped_column(String(128))
    provider_id: Mapped[str] = mapped_column(String(128))
    category: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String)
    destination: Mapped[str] = mapped_column(String)
    origin: Mapped[str | None] = mapped_column(String)
    # Instants are stored in UTC; the offer's own offsets are kept so times display as quoted.
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    starts_offset_minutes: Mapped[int] = mapped_column(Integer)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_offset_minutes: Mapped[int] = mapped_column(Integer)
    travelers: Mapped[int] = mapped_column(Integer)
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    revision: Mapped[str] = mapped_column(String)
    valid_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    available: Mapped[bool]
    restrictions: Mapped[list[str]] = mapped_column(JSONB)
    # The provider's response exactly as received. Never updated.
    offer_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    added_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
