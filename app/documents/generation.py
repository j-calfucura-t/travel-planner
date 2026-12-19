"""The worker's half of documents: turn a queued document into a published file.

Each attempt is three steps. (1) Under the work row's lock: count the attempt and record
`running`; commit. (2) With no transaction open: render from the stored snapshot and publish the
file under a name unique to this attempt. (3) Under the same lock: record `ready` with path,
hash and size and drop the work row; commit. A crash between (2) and (3) leaves a file nobody
points to and a `running` document whose lease expires, so another attempt publishes under a
new name. Because (3) needs the work row, at most one attempt ever records `ready`."""

import logging
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.config import Settings
from app.documents import storage
from app.documents.models import Document, DocumentEvent, DocumentWork
from app.documents.render import render_html
from app.events import service as events

log = logging.getLogger("app.documents")
MAX_ERROR = 500


def claim_due(session: Session, now: datetime, lease: timedelta, limit: int) -> list[uuid.UUID]:
    """Lease up to `limit` due documents. SKIP LOCKED + lease: workers never share one."""
    due = (
        select(DocumentWork.document_id)
        .where(
            DocumentWork.next_attempt_at <= now,
            or_(DocumentWork.leased_until.is_(None), DocumentWork.leased_until < now),
        )
        .order_by(DocumentWork.next_attempt_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    claimed = session.scalars(
        update(DocumentWork)
        .where(DocumentWork.document_id.in_(due.scalar_subquery()))
        .values(leased_until=now + lease)
        .returning(DocumentWork.document_id)
    ).all()
    session.commit()
    return list(claimed)


def _event(session: Session, document: Document, now: datetime, **values: object) -> None:
    """Last in its transaction (events.record takes the trip's event lock)."""
    session.add(DocumentEvent(document_id=document.id, created_at=now, **values))
    events.record(session, document.trip_id, "document", str(document.id), now)


def _start(
    session: Session, settings: Settings, document_id: uuid.UUID, now: datetime
) -> tuple[Document, int] | None:
    with session.begin():
        work = session.get(DocumentWork, document_id, with_for_update=True)
        if work is None:
            return None  # finished meanwhile
        document = session.get_one(Document, document_id)
        if work.attempts >= settings.document_max_attempts:
            # Every allowed attempt started and none finished: each was interrupted.
            error = f"Gave up after {work.attempts} attempts; the last one was interrupted."
            attempts = work.attempts
            session.delete(work)
            _event(session, document, now, status="failed", attempt=attempts, error=error)
            return None
        work.attempts += 1
        _event(session, document, now, status="running", attempt=work.attempts)
        return document, work.attempts


def _record_ready(
    session: Session, document: Document, attempt: int, published: storage.Published, now: datetime
) -> str:
    with session.begin():
        work = session.get(DocumentWork, document.id, with_for_update=True)
        if work is None:
            return "superseded"  # another attempt finished first; this file is an orphan
        session.delete(work)
        _event(
            session,
            document,
            now,
            status="ready",
            attempt=attempt,
            path=published.path,
            sha256=published.sha256,
            size_bytes=published.size_bytes,
        )
    return "ready"


def _record_failure(
    session: Session,
    settings: Settings,
    document: Document,
    attempt: int,
    exc: Exception,
    now: datetime,
) -> str:
    error = f"{type(exc).__name__}: {exc}"[:MAX_ERROR]
    with session.begin():
        work = session.get(DocumentWork, document.id, with_for_update=True)
        if work is None:
            return "superseded"
        if work.attempts >= settings.document_max_attempts:
            session.delete(work)
            _event(session, document, now, status="failed", attempt=attempt, error=error)
            return "failed"
        delay = settings.document_retry_seconds * 2 ** (work.attempts - 1)
        work.next_attempt_at = now + timedelta(seconds=delay)
        work.leased_until = None
        _event(session, document, now, status="queued", attempt=attempt, error=error)
    return "queued"


def generate(session: Session, settings: Settings, document_id: uuid.UUID, now: datetime) -> str:
    """One attempt for one leased document. Returns what became of it."""
    started = _start(session, settings, document_id, now)
    if started is None:
        return "skipped"
    document, attempt = started
    relative = f"{document.trip_id}/{document.id}.{attempt}.html"
    try:
        content = render_html(document.snapshot)
        published = storage.publish(Path(settings.documents_dir), relative, content)
    except Exception as exc:
        log.exception("document %s attempt %s failed", document.id, attempt)
        return _record_failure(session, settings, document, attempt, exc, now)
    return _record_ready(session, document, attempt, published, now)
