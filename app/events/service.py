"""Record a trip event inside the caller's transaction (commits with the change it describes).

Ids come from a sequence, so without care a transaction could take id 10 and commit after
another committed id 11; a stream that already sent 11 would never send 10. record() takes a
per-trip lock held until commit, so a trip's events commit in id order.

Call record() as the LAST statement before commit. The lock is taken after every other lock
the transaction needs, so it can never be part of a lock cycle (a transaction holding it never
waits for a row another event-writer holds).
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.events.models import TripEvent
from app.trips.models import TripMember

BATCH = 100


def record(session: Session, trip_id: uuid.UUID, kind: str, ref_id: str, at: datetime) -> None:
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"trip_events:{trip_id}"},
    )
    session.add(TripEvent(trip_id=trip_id, kind=kind, ref_id=ref_id, created_at=at))


@dataclass(frozen=True)
class EventOut:
    id: int
    kind: str
    ref_id: str
    at: datetime


def latest_id(session: Session, trip_id: uuid.UUID) -> int:
    latest = session.scalar(select(func.max(TripEvent.id)).where(TripEvent.trip_id == trip_id))
    session.rollback()
    return int(latest or 0)


def poll(
    session: Session, trip_id: uuid.UUID, user_id: uuid.UUID, after: int
) -> tuple[bool, list[EventOut]]:
    """(still a member?, the trip's next events after `after`), read in one transaction.
    A user who is no longer a member gets no events at all."""
    try:
        if session.get(TripMember, (trip_id, user_id)) is None:
            return False, []
        rows = session.scalars(
            select(TripEvent)
            .where(TripEvent.trip_id == trip_id, TripEvent.id > after)
            .order_by(TripEvent.id)
            .limit(BATCH)
        ).all()
        return True, [EventOut(e.id, e.kind, e.ref_id, e.created_at) for e in rows]
    finally:
        session.rollback()
