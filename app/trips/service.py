"""Trip use cases. Each public function owns its transaction."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.auth.models import User
from app.auth.schemas import UserOut
from app.errors import AppError, not_found
from app.events import service as events
from app.trips.models import Trip, TripDestination, TripMember
from app.trips.schemas import (
    DestinationIn,
    DestinationOut,
    MemberOut,
    TripCreate,
    TripOut,
    TripSummaryOut,
    TripUpdate,
)


def _now() -> datetime:
    return datetime.now(UTC)


def _destinations(trip_id: uuid.UUID, items: list[DestinationIn]) -> list[TripDestination]:
    return [
        TripDestination(
            trip_id=trip_id, position=i, name=d.name, starts_on=d.starts_on, ends_on=d.ends_on
        )
        for i, d in enumerate(items)
    ]


def trip_view(trip: Trip, role: str) -> TripOut:
    return TripOut(
        id=trip.id,
        name=trip.name,
        origin=trip.origin,
        travelers=trip.travelers,
        budget=f"{trip.budget:.2f}",
        starts_on=trip.destinations[0].starts_on,
        ends_on=trip.destinations[-1].ends_on,
        destinations=[
            DestinationOut(
                position=d.position, name=d.name, starts_on=d.starts_on, ends_on=d.ends_on
            )
            for d in trip.destinations
        ],
        members=[
            MemberOut(user=UserOut.model_validate(m.user), role=m.role)
            for m in sorted(trip.members, key=lambda m: (-(m.role == "organizer"), m.user.handle))
        ],
        my_role=role,
        version=trip.version,
        created_at=trip.created_at,
        updated_at=trip.updated_at,
    )


def load_trip(session: Session, trip_id: uuid.UUID) -> Trip:
    trip = session.scalar(
        select(Trip).where(Trip.id == trip_id).execution_options(populate_existing=True)
    )
    if trip is None:
        raise not_found("Trip")
    return trip


def create_trip(session: Session, user: User, data: TripCreate) -> TripOut:
    now = _now()
    trip = Trip(
        id=uuid.uuid4(),
        name=data.name,
        origin=data.origin,
        travelers=data.travelers,
        budget=Decimal(data.budget),
        version=1,
        created_by=user.id,
        created_at=now,
        updated_at=now,
    )
    trip.destinations = _destinations(trip.id, data.destinations)
    trip.members = [TripMember(trip_id=trip.id, user_id=user.id, role="organizer", added_at=now)]
    session.add(trip)
    session.commit()
    return trip_view(load_trip(session, trip.id), "organizer")


def list_trips(session: Session, user: User) -> list[TripSummaryOut]:
    rows = session.execute(
        select(Trip, TripMember.role)
        .join(TripMember, TripMember.trip_id == Trip.id)
        .where(TripMember.user_id == user.id)
        .order_by(Trip.created_at)
    ).all()
    return [
        TripSummaryOut(
            id=trip.id,
            name=trip.name,
            starts_on=trip.destinations[0].starts_on,
            ends_on=trip.destinations[-1].ends_on,
            my_role=role,
            version=trip.version,
        )
        for trip, role in rows
    ]


def get_trip(session: Session, trip_id: uuid.UUID, role: str) -> TripOut:
    return trip_view(load_trip(session, trip_id), role)


def bump_version(
    session: Session,
    trip_id: uuid.UUID,
    expected_version: int,
    current_state: Callable[[], Any],
    **changes: Any,
) -> int:
    """Optimistic concurrency: advance the trip version only if it is still `expected_version`.

    Runs in the caller's transaction, so the version bump and the change commit together.
    On mismatch the transaction is rolled back and a 409 carries the current state.
    """
    new_version = session.scalar(
        update(Trip)
        .where(Trip.id == trip_id, Trip.version == expected_version)
        .values(version=Trip.version + 1, updated_at=_now(), **changes)
        .returning(Trip.version)
    )
    if new_version is None:
        session.rollback()
        raise AppError(
            409,
            "VERSION_CONFLICT",
            "Someone else saved a change first. Review the current state and reapply yours.",
            extra={"current": current_state()},
        )
    return int(new_version)


def update_trip(session: Session, trip_id: uuid.UUID, role: str, data: TripUpdate) -> TripOut:
    fields = data.model_dump(exclude_unset=True, include={"name", "origin", "travelers", "budget"})
    if "budget" in fields:
        fields["budget"] = Decimal(fields["budget"])
    version = bump_version(
        session,
        trip_id,
        data.expected_version,
        lambda: get_trip(session, trip_id, role).model_dump(mode="json"),
        **fields,
    )
    if data.destinations is not None:
        session.execute(delete(TripDestination).where(TripDestination.trip_id == trip_id))
        session.add_all(_destinations(trip_id, data.destinations))
    events.record(session, trip_id, "trip", str(version), _now())  # last: see record
    session.commit()
    return get_trip(session, trip_id, role)


def set_member_role(
    session: Session, trip_id: uuid.UUID, user_id: uuid.UUID, role: str, viewer_role: str
) -> TripOut:
    if session.get(User, user_id) is None:
        raise not_found("User")
    written = session.scalar(
        insert(TripMember)
        .values(trip_id=trip_id, user_id=user_id, role=role, added_at=_now())
        .on_conflict_do_update(
            index_elements=[TripMember.trip_id, TripMember.user_id],
            set_={"role": role},
            where=TripMember.role != "organizer",
        )
        .returning(TripMember.role)
    )
    if written is None:  # the guard skipped the update: the target is the organizer
        session.rollback()
        raise _organizer_is_fixed()
    events.record(session, trip_id, "members", str(user_id), _now())  # last: see record
    session.commit()
    return get_trip(session, trip_id, viewer_role)


def remove_member(session: Session, trip_id: uuid.UUID, user_id: uuid.UUID) -> None:
    member = session.get(TripMember, (trip_id, user_id))
    if member is None:
        raise not_found("Member")
    if member.role == "organizer":
        raise _organizer_is_fixed()
    session.delete(member)
    events.record(session, trip_id, "members", str(user_id), _now())  # last: see record
    session.commit()


def _organizer_is_fixed() -> AppError:
    return AppError(
        409, "CANNOT_CHANGE_ORGANIZER", "The organizer cannot be removed or given another role."
    )
