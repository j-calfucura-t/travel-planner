"""Background worker: `python -m app.worker`. One loop; each pass reconciles due bookings
and generates queued documents.

Stops between passes on SIGTERM/SIGINT; an attempt interrupted mid-check keeps its lease
until it expires and is then checked again (every check is safe to repeat)."""

import logging
import signal
import threading
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session, sessionmaker

from app.bookings.reconcile import check_attempt, claim_due
from app.config import Settings
from app.db import make_engine, make_session_factory
from app.documents import generation
from app.providers.client import ProviderClient
from app.providers.deps import make_provider_client

log = logging.getLogger("app.worker")
BATCH = 20


def run_sweep(
    sessions: sessionmaker[Session],
    provider: ProviderClient,
    settings: Settings,
    now: datetime | None = None,
) -> int:
    """Check every due attempt once. Returns how many were claimed."""
    now = now or datetime.now(UTC)
    lease = timedelta(seconds=settings.booking_stale_after_seconds)
    with sessions() as session:
        claimed = claim_due(session, now, lease, BATCH)
    for attempt_id in claimed:
        with sessions() as session:
            try:
                status = check_attempt(session, provider, settings, attempt_id, now, counted=True)
                log.info("booking %s checked: %s", attempt_id, status)
            except Exception:  # one bad attempt must not stop the others; its lease expires
                log.exception("booking %s check failed", attempt_id)
    return len(claimed)


def run_document_sweep(
    sessions: sessionmaker[Session], settings: Settings, now: datetime | None = None
) -> int:
    """One generation attempt for every due document. Returns how many were claimed."""
    now = now or datetime.now(UTC)
    lease = timedelta(seconds=settings.document_lease_seconds)
    with sessions() as session:
        claimed = generation.claim_due(session, now, lease, BATCH)
    for document_id in claimed:
        with sessions() as session:
            try:
                result = generation.generate(session, settings, document_id, now)
                log.info("document %s: %s", document_id, result)
            except Exception:  # one bad document must not stop the others; its lease expires
                log.exception("document %s generation failed", document_id)
    return len(claimed)


class Worker:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        provider: ProviderClient,
        settings: Settings,
        poll_seconds: float,
    ) -> None:
        self.sessions, self.provider, self.settings = sessions, provider, settings
        self.poll_seconds = poll_seconds
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run_forever(self) -> None:
        while not self._stop.is_set():
            try:
                claimed = run_sweep(self.sessions, self.provider, self.settings)
                claimed += run_document_sweep(self.sessions, self.settings)
            except Exception:
                log.exception("sweep failed")
                claimed = 0
            if claimed == 0:
                self._stop.wait(self.poll_seconds)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = Settings()
    engine = make_engine(settings.database_url)
    provider = make_provider_client(settings)
    worker = Worker(make_session_factory(engine), provider, settings, settings.worker_poll_seconds)
    signal.signal(signal.SIGTERM, lambda *_: worker.stop())
    signal.signal(signal.SIGINT, lambda *_: worker.stop())
    log.info("worker started")
    worker.run_forever()
    provider.close()
    engine.dispose()
    log.info("worker stopped")


if __name__ == "__main__":
    main()
