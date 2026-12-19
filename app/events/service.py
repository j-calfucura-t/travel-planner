"""Record a trip event inside the caller's transaction (commits with the change it describes)."""

import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from app.events.models import TripEvent


def record(session: Session, trip_id: uuid.UUID, kind: str, ref_id: str, at: datetime) -> None:
    session.add(TripEvent(trip_id=trip_id, kind=kind, ref_id=ref_id, created_at=at))
