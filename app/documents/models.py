"""Document history. documents and document_events are insert-only (database triggers reject
UPDATE and DELETE); a document's status is its latest event. document_work is the only mutable
table: whether a document still needs the worker, and who holds it."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Document(Base):
    """One requested document: the trip information it shows, frozen when it was requested."""

    __tablename__ = "documents"
    __table_args__ = (Index("ix_documents_trip_hash", "trip_id", "snapshot_hash"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    trip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("trips.id"))
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    trip_version: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    snapshot_hash: Mapped[str] = mapped_column(String(64))


class DocumentEvent(Base):
    """Everything that happened to a document, in order. The latest event's status is current."""

    __tablename__ = "document_events"
    __table_args__ = (Index("ix_document_events_document_latest", "document_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id"))
    status: Mapped[str] = mapped_column(String(20))  # queued, running, ready, failed
    attempt: Mapped[int] = mapped_column(Integer)
    path: Mapped[str | None] = mapped_column(String)  # relative to APP_DOCUMENTS_DIR
    sha256: Mapped[str | None] = mapped_column(String(64))
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DocumentWork(Base):
    """A document the worker still has to generate. Deleted once it is ready or failed."""

    __tablename__ = "document_work"

    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id"), primary_key=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    leased_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
