"""Controllable clock, persisted in the database so it survives restarts."""

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from provider_mock.models import ClockRow


def _row(session: Session) -> ClockRow:
    row = session.get(ClockRow, 1)
    if row is None:
        row = ClockRow(id=1, offset_us=0, frozen_at=None)
        session.add(row)
        session.flush()
    return row


def now(session: Session) -> datetime:
    row = _row(session)
    if row.frozen_at is not None:
        return row.frozen_at
    return datetime.now(UTC) + timedelta(microseconds=row.offset_us)


def set_time(session: Session, at: datetime, frozen: bool) -> None:
    row = _row(session)
    if frozen:
        row.frozen_at = at
        row.offset_us = 0
    else:
        row.frozen_at = None
        row.offset_us = int((at - datetime.now(UTC)) / timedelta(microseconds=1))


def advance(session: Session, seconds: float) -> None:
    row = _row(session)
    if row.frozen_at is not None:
        row.frozen_at = row.frozen_at + timedelta(seconds=seconds)
    else:
        row.offset_us += int(seconds * 1_000_000)
