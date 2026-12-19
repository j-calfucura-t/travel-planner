"""Document requests. A request freezes the trip into a snapshot and queues it for the worker.

Two short transactions: (1) read the trip and itinerary views in one REPEATABLE READ snapshot,
so the document shows one consistent state; (2) under a per-trip advisory lock, return the
trip's existing document with the same content hash unless it failed, or insert a new one with
its queued event and work row. The lock makes concurrent identical requests create one
document; the content hash (not the read time) decides "identical"."""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.documents.models import Document, DocumentEvent, DocumentWork
from app.documents.schemas import DocumentOut
from app.documents.snapshot import build_snapshot, snapshot_hash
from app.errors import not_found
from app.events import service as events
from app.itinerary.service import itinerary_view
from app.trips.service import load_trip, trip_view

LIVE = ("queued", "running", "ready")


def _now() -> datetime:
    return datetime.now(UTC)


def _read_snapshot(session: Session, trip_id: uuid.UUID, role: str) -> dict[str, Any]:
    # Isolation is per transaction and must come first: end whatever read the dependencies left
    # open (Postgres raises, rather than ignores, a SET TRANSACTION after the first query).
    session.rollback()
    session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
    try:
        as_of = _now()
        trip = trip_view(load_trip(session, trip_id), role).model_dump(mode="json")
        itinerary = itinerary_view(session, trip_id).model_dump(mode="json")
    finally:
        session.rollback()  # read-only
    return build_snapshot(trip, itinerary, as_of)


def latest_events(
    session: Session, document_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, DocumentEvent]:
    if not document_ids:
        return {}
    latest = (
        select(func.max(DocumentEvent.id))
        .where(DocumentEvent.document_id.in_(document_ids))
        .group_by(DocumentEvent.document_id)
    )
    rows = session.scalars(select(DocumentEvent).where(DocumentEvent.id.in_(latest)))
    return {e.document_id: e for e in rows}


def _view(document: Document, event: DocumentEvent) -> DocumentOut:
    ready = event.status == "ready"
    return DocumentOut(
        id=document.id,
        trip_id=document.trip_id,
        status=event.status,  # validated against schemas.Status
        as_of=document.as_of,
        trip_version=document.trip_version,
        requested_by=document.requested_by,
        requested_at=document.requested_at,
        attempts=event.attempt,
        error=event.error,
        sha256=event.sha256 if ready else None,
        size_bytes=event.size_bytes if ready else None,
        download_url=(
            f"/api/trips/{document.trip_id}/documents/{document.id}/file" if ready else None
        ),
    )


def request_document(
    session: Session, trip_id: uuid.UUID, user_id: uuid.UUID, role: str
) -> tuple[DocumentOut, bool]:
    """Returns (document, created)."""
    snapshot = _read_snapshot(session, trip_id, role)
    digest = snapshot_hash(snapshot)
    with session.begin():
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"documents:{trip_id}"},
        )
        same = session.scalars(
            select(Document)
            .where(Document.trip_id == trip_id, Document.snapshot_hash == digest)
            .order_by(Document.requested_at.desc())
        ).all()
        latest = latest_events(session, [d.id for d in same])
        for document in same:
            if latest[document.id].status in LIVE:
                return _view(document, latest[document.id]), False

        now = _now()
        document = Document(
            id=uuid.uuid4(),
            trip_id=trip_id,
            requested_by=user_id,
            requested_at=now,
            as_of=datetime.fromisoformat(snapshot["as_of"]),
            trip_version=snapshot["trip_version"],
            snapshot=snapshot,
            snapshot_hash=digest,
        )
        event = DocumentEvent(document_id=document.id, status="queued", attempt=0, created_at=now)
        session.add(document)
        session.flush()  # documents before the rows that reference it
        session.add_all(
            [event, DocumentWork(document_id=document.id, attempts=0, next_attempt_at=now)]
        )
        events.record(session, trip_id, "document", str(document.id), now)
    return _view(document, event), True


def list_documents(session: Session, trip_id: uuid.UUID) -> list[DocumentOut]:
    documents = session.scalars(
        select(Document)
        .where(Document.trip_id == trip_id)
        .order_by(Document.requested_at.desc(), Document.id)
    ).all()
    latest = latest_events(session, [d.id for d in documents])
    session.rollback()
    return [_view(d, latest[d.id]) for d in documents]


def get_document(session: Session, trip_id: uuid.UUID, document_id: uuid.UUID) -> DocumentOut:
    document = session.get(Document, document_id)
    if document is None or document.trip_id != trip_id:
        session.rollback()
        raise not_found("Document")
    latest = latest_events(session, [document.id])
    session.rollback()
    return _view(document, latest[document.id])
