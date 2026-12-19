"""Is a ready document's file still the one that was published? Used by downloads and by the
worker's periodic check. A damaged or missing file is recorded as a `failed` event (history is
insert-only), so the document is never served and can be generated again."""

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.documents import storage
from app.documents.models import Document, DocumentEvent
from app.documents.service import latest_events, view
from app.errors import AppError, not_found
from app.events import service as events


@dataclass(frozen=True)
class ReadyFile:
    """What a check needs, copied out of the ORM objects so it survives the end of the read
    (a rollback expires ORM objects; touching them again would start a new transaction)."""

    document_id: uuid.UUID
    trip_id: uuid.UUID
    event_id: int
    attempt: int
    path: str
    sha256: str
    size_bytes: int

    @classmethod
    def of(cls, document: Document, event: DocumentEvent) -> "ReadyFile":
        return cls(
            document.id,
            document.trip_id,
            event.id,
            event.attempt,
            event.path or "",
            event.sha256 or "",
            event.size_bytes or 0,
        )


def resolve(root: Path, relative: str) -> Path | None:
    """The file's location, or None if the recorded path points outside the documents root."""
    base = root.resolve()
    path = (base / relative).resolve()
    return path if path.is_relative_to(base) and path != base else None


def read_verified(root: Path, ready: ReadyFile) -> tuple[bytes | None, str | None]:
    """(content, None) if the file matches its recorded hash and size, else (None, problem)."""
    path = resolve(root, ready.path)
    if path is None:
        return None, "the recorded path is outside the documents directory"
    try:
        content = path.read_bytes()
    except FileNotFoundError:
        return None, "the file is missing"
    except OSError as exc:
        return None, f"the file cannot be read ({type(exc).__name__})"
    digest, size = storage.sha256_bytes(content), len(content)
    if digest != ready.sha256 or size != ready.size_bytes:
        return None, "the file does not match the hash recorded when it was published"
    return content, None


def mark_damaged(session: Session, ready: ReadyFile, problem: str, now: datetime) -> None:
    """Record `failed` unless the document already moved on (another check got there first)."""
    with session.begin():
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"document:{ready.document_id}"},
        )
        latest = latest_events(session, [ready.document_id])[ready.document_id]
        if latest.id != ready.event_id:
            return
        session.add(
            DocumentEvent(
                document_id=ready.document_id,
                status="failed",
                attempt=ready.attempt,
                path=ready.path,
                error=f"File integrity check failed: {problem}. Generate the document again.",
                created_at=now,
            )
        )
        events.record(session, ready.trip_id, "document", str(ready.document_id), now)


def ready_files(session: Session) -> list[ReadyFile]:
    documents = session.scalars(select(Document)).all()
    latest = latest_events(session, [d.id for d in documents])
    return [ReadyFile.of(d, latest[d.id]) for d in documents if latest[d.id].status == "ready"]


def referenced_paths(session: Session) -> set[str]:
    rows = session.execute(
        text("SELECT path FROM document_events WHERE status = 'ready' AND path IS NOT NULL")
    )
    return {r[0] for r in rows}


def documents_in_work(session: Session) -> set[uuid.UUID]:
    return set(session.scalars(text("SELECT document_id FROM document_work")))


@dataclass(frozen=True)
class DocumentFile:
    content: bytes
    filename: str
    sha256: str


def _filename(document: Document) -> str:
    name = re.sub(r"[^A-Za-z0-9]+", "-", document.snapshot["trip"]["name"]).strip("-")[:60]
    return f"{name or 'trip'}-v{document.trip_version}.html"


def fetch_file(
    session: Session, settings: Settings, trip_id: uuid.UUID, document_id: uuid.UUID
) -> DocumentFile:
    """The ready file's bytes, verified against the recorded hash before they are served."""
    document = session.get(Document, document_id)
    if document is None or document.trip_id != trip_id:
        session.rollback()
        raise not_found("Document")
    event = latest_events(session, [document.id])[document.id]
    shown = view(document, event)
    ready, filename = ReadyFile.of(document, event), _filename(document)
    session.rollback()
    if shown.status != "ready":
        raise AppError(
            409,
            "DOCUMENT_NOT_READY",
            f"The document is {shown.status}; it can be downloaded once it is ready.",
            extra={"document": shown.model_dump(mode="json")},
        )
    # Read once, check those bytes, serve those bytes: nothing unverified reaches the client.
    content, problem = read_verified(Path(settings.documents_dir), ready)
    if content is None:
        mark_damaged(session, ready, problem or "unknown", datetime.now(UTC))
        raise AppError(
            409,
            "DOCUMENT_DAMAGED",
            "The document's file failed its integrity check and will not be served. "
            "Generate the document again.",
        )
    return DocumentFile(content, filename, ready.sha256)


@dataclass(frozen=True)
class FileReport:
    damaged: int
    removed: int


def reconcile_files(session: Session, settings: Settings, now: datetime) -> FileReport:
    """Re-check every ready file; remove published files no document points to, and temporary
    files older than the lease. Files are listed before the database is read: a file whose
    document is still being generated is skipped (an attempt may yet record it), and a
    document that finished already recorded its path, so its file is never taken for an
    orphan."""
    root = Path(settings.documents_dir)
    published = [p for p in root.glob("*/*.html") if p.parent.name != storage.TMP]
    temporary = list((root / storage.TMP).glob("*")) if (root / storage.TMP).is_dir() else []

    ready = ready_files(session)
    referenced = referenced_paths(session)
    in_work = documents_in_work(session)
    session.rollback()

    damaged = 0
    for file in ready:
        _, problem = read_verified(root, file)
        if problem is not None:
            mark_damaged(session, file, problem, now)
            damaged += 1

    removed = 0
    for path in published:
        try:
            document_id = uuid.UUID(path.name.split(".", 1)[0])
        except ValueError:
            continue  # not ours: leave it
        if document_id in in_work or f"{path.parent.name}/{path.name}" in referenced:
            continue
        path.unlink(missing_ok=True)
        removed += 1
    stale_before = (now - timedelta(seconds=settings.document_lease_seconds)).timestamp()
    for path in temporary:
        if path.is_file() and path.stat().st_mtime < stale_before:
            path.unlink(missing_ok=True)
            removed += 1
    return FileReport(damaged, removed)
