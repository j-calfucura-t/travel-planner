"""Record a trip event inside the caller's transaction (commits with the change it describes).

Ids come from a sequence, so without care a transaction could take id 10 and commit after
another committed id 11; a stream that already sent 11 would never send 10. record() takes a
per-trip lock held until commit, so a trip's events commit in id order.

Call record() as the LAST statement before commit. The lock is taken after every other lock
the transaction needs, so it can never be part of a lock cycle (a transaction holding it never
waits for a row another event-writer holds).
"""

import uuid
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.events.models import TripEvent


def record(session: Session, trip_id: uuid.UUID, kind: str, ref_id: str, at: datetime) -> None:
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"trip_events:{trip_id}"},
    )
    session.add(TripEvent(trip_id=trip_id, kind=kind, ref_id=ref_id, created_at=at))
