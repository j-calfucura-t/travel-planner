"""trip_events: an insert-only outbox of state changes per trip (read by the SSE stream).
A database trigger rejects UPDATE and DELETE."""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class TripEvent(Base):
    __tablename__ = "trip_events"
    __table_args__ = (Index("ix_trip_events_trip_id_id", "trip_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    trip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("trips.id"))
    kind: Mapped[str] = mapped_column(String(40))
    ref_id: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
