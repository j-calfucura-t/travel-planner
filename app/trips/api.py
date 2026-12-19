"""Trip and member routes. Every {trip_id} route depends on require_trip_role."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.auth.deps import CurrentUser, SessionDep
from app.trips import service
from app.trips.deps import TripAccess, require_trip_role
from app.trips.schemas import MemberRoleIn, TripCreate, TripOut, TripSummaryOut, TripUpdate

router = APIRouter(prefix="/api/trips", tags=["trips"])

Viewer = Annotated[TripAccess, Depends(require_trip_role("viewer"))]
Organizer = Annotated[TripAccess, Depends(require_trip_role("organizer"))]


@router.get("")
def list_trips(user: CurrentUser, session: SessionDep) -> list[TripSummaryOut]:
    return service.list_trips(session, user)


@router.post("", status_code=201)
def create_trip(body: TripCreate, user: CurrentUser, session: SessionDep) -> TripOut:
    return service.create_trip(session, user, body)


@router.get("/{trip_id}")
def get_trip(access: Viewer, session: SessionDep) -> TripOut:
    return service.get_trip(session, access.trip_id, access.role)


@router.patch("/{trip_id}")
def update_trip(body: TripUpdate, access: Organizer, session: SessionDep) -> TripOut:
    return service.update_trip(session, access.trip_id, access.role, body)


@router.put("/{trip_id}/members/{user_id}")
def set_member(
    user_id: uuid.UUID, body: MemberRoleIn, access: Organizer, session: SessionDep
) -> TripOut:
    return service.set_member_role(session, access.trip_id, user_id, body.role, access.role)


@router.delete("/{trip_id}/members/{user_id}", status_code=204)
def remove_member(user_id: uuid.UUID, access: Organizer, session: SessionDep) -> Response:
    service.remove_member(session, access.trip_id, user_id)
    return Response(status_code=204)
