"""Booking routes. Every {trip_id} route depends on require_trip_role."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.auth.deps import SessionDep, SettingsDep
from app.bookings import service
from app.bookings.schemas import AttemptOut, BookingRequestIn, ReviewOut
from app.providers.deps import ProviderDep
from app.trips.deps import TripAccess, require_trip_role

router = APIRouter(prefix="/api/trips/{trip_id}", tags=["bookings"])

Viewer = Annotated[TripAccess, Depends(require_trip_role("viewer"))]
Editor = Annotated[TripAccess, Depends(require_trip_role("editor"))]


@router.get("/itinerary/items/{item_id}/booking-review")
def review_booking(
    item_id: uuid.UUID, access: Editor, session: SessionDep, provider: ProviderDep
) -> ReviewOut:
    return service.review(session, provider, access.trip_id, item_id)


@router.post("/itinerary/items/{item_id}/bookings", status_code=201)
def request_booking(
    item_id: uuid.UUID,
    body: BookingRequestIn,
    access: Editor,
    session: SessionDep,
    settings: SettingsDep,
    provider: ProviderDep,
    response: Response,
) -> AttemptOut:
    """201 with the new attempt (its status says what the provider answered), or 200 with the
    item's existing active attempt: a double click never books twice."""
    attempt, created = service.request_booking(
        session, provider, settings, access.trip_id, item_id, access.user.id, body
    )
    if not created:
        response.status_code = 200
    return attempt


@router.get("/bookings")
def list_bookings(access: Viewer, session: SessionDep) -> list[AttemptOut]:
    return service.list_attempts(session, access.trip_id)


@router.get("/bookings/{attempt_id}")
def get_booking(attempt_id: uuid.UUID, access: Viewer, session: SessionDep) -> AttemptOut:
    return service.get_attempt(session, access.trip_id, attempt_id)


@router.post("/bookings/{attempt_id}/check")
def check_booking(
    attempt_id: uuid.UUID,
    access: Editor,
    session: SessionDep,
    settings: SettingsDep,
    provider: ProviderDep,
) -> AttemptOut:
    """Ask the provider again now. Safe to repeat: lookups and same-key replays never book twice."""
    return service.check_now(session, provider, settings, access.trip_id, attempt_id)
