"""Trip event stream (Server-Sent Events). Authorized by require_trip_role like every trip route.

Events are hints (kind and id), never state. A fresh connection gets `ready` with the trip's
current position: the client opens the stream, then fetches state, so nothing falls between.
A reconnecting client sends Last-Event-ID and receives every event after it, in order. Each
poll re-checks membership; a removed member gets `revoked` and the stream ends. Streams end
after APP_EVENTS_MAX_STREAM_SECONDS and the browser reconnects (bounded lifetime also keeps
shutdowns quick). Database work runs in a thread with a short session per poll, so an open
stream holds no connection."""

import json
import time
from collections.abc import AsyncIterator
from typing import Annotated

import anyio
from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, sessionmaker

from app.auth.deps import SessionDep, SettingsDep
from app.errors import AppError
from app.events import service
from app.trips.deps import TripAccess, require_trip_role

router = APIRouter(prefix="/api/trips/{trip_id}", tags=["events"])

Viewer = Annotated[TripAccess, Depends(require_trip_role("viewer"))]
RETRY_MS = 1000


def _message(event: str, data: object, event_id: int | None = None) -> str:
    lines = [f"id: {event_id}"] if event_id is not None else []
    lines += [f"event: {event}", f"data: {json.dumps(data, separators=(',', ':'))}"]
    return "\n".join(lines) + "\n\n"


def _parse_last_event_id(value: str | None) -> int | None:
    if value is None or value == "":
        return None
    if not value.isdigit():
        raise AppError(
            422,
            "VALIDATION_FAILED",
            "Last-Event-ID must be an event id from this stream.",
            extra={},
        )
    return int(value)


@router.get("/events", response_class=StreamingResponse)
async def trip_events(
    request: Request,
    access: Viewer,
    session: SessionDep,
    settings: SettingsDep,
    last_event_id: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    sessions: sessionmaker[Session] = request.app.state.sessions
    resume_from = _parse_last_event_id(last_event_id)
    trip_id, user_id = access.trip_id, access.user.id
    # Reading access.user may have reopened a transaction on the request's session; end it now,
    # or it would stay open (holding locks) for the whole life of the stream.
    session.close()

    def latest() -> int:
        with sessions() as session:
            return service.latest_id(session, trip_id)

    def poll(after: int) -> tuple[bool, list[service.EventOut]]:
        with sessions() as session:
            return service.poll(session, trip_id, user_id, after)

    position = await anyio.to_thread.run_sync(latest)
    # A position beyond the trip's newest event cannot come from this stream (e.g. the
    # database was reset): start fresh, and `ready` tells the client to refetch.
    fresh = resume_from is None or resume_from > position
    if not fresh and resume_from is not None:
        position = resume_from

    async def stream() -> AsyncIterator[str]:
        nonlocal position
        yield f"retry: {RETRY_MS}\n"
        if fresh:
            yield _message("ready", {"latest_id": position}, position)
        opened = last_sent = time.monotonic()
        while not await request.is_disconnected():
            member, batch = await anyio.to_thread.run_sync(poll, position)
            if not member:
                yield _message("revoked", {"reason": "You are no longer a member of this trip."})
                return
            for event in batch:
                data = {"kind": event.kind, "ref_id": event.ref_id, "at": event.at.isoformat()}
                yield _message(event.kind, data, event.id)
                position = event.id
            now = time.monotonic()
            if batch:
                last_sent = now
            elif now - last_sent >= settings.events_heartbeat_seconds:
                yield ": keepalive\n\n"
                last_sent = now
            if now - opened >= settings.events_max_stream_seconds:
                return
            if len(batch) < service.BATCH:
                await anyio.sleep(settings.events_poll_seconds)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
