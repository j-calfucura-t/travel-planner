"""Trips, their ordered destinations and members. `version` guards every trip/itinerary write."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

ROLES = ("viewer", "editor", "organizer")


class Trip(Base):
    __tablename__ = "trips"
    __table_args__ = (
        CheckConstraint("travelers BETWEEN 1 AND 20", name="ck_trips_travelers"),
        CheckConstraint("budget >= 0", name="ck_trips_budget_nonnegative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200))
    origin: Mapped[str] = mapped_column(String(200))
    travelers: Mapped[int] = mapped_column(Integer)
    budget: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    destinations: Mapped[list["TripDestination"]] = relationship(
        order_by="TripDestination.position", cascade="all, delete-orphan"
    )
    members: Mapped[list["TripMember"]] = relationship(cascade="all, delete-orphan")


class TripDestination(Base):
    __tablename__ = "trip_destinations"
    __table_args__ = (
        UniqueConstraint("trip_id", "position"),
        CheckConstraint("starts_on <= ends_on", name="ck_trip_destinations_dates"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    trip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(200))
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)


class TripMember(Base):
    __tablename__ = "trip_members"
    __table_args__ = (
        CheckConstraint("role IN ('viewer', 'editor', 'organizer')", name="ck_trip_members_role"),
        Index(
            "uq_trip_members_one_organizer",
            "trip_id",
            unique=True,
            postgresql_where=text("role = 'organizer'"),
        ),
    )

    trip_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("trips.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(16))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    user = relationship("User", lazy="joined")
