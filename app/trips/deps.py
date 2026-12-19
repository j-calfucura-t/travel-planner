"""The single trip authorization dependency used by every trip-scoped route.

Nonmembers get 404 (indistinguishable from a trip that does not exist); members without
the required role get 403. Each dependency carries `min_role` so tests can verify that every
`{trip_id}` route declares one.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.orm import Session

from app.auth.deps import CurrentUser, SessionDep
from app.auth.models import User
from app.errors import AppError, not_found
from app.trips.models import TripMember

Role = Literal["viewer", "editor", "organizer"]
RANK: dict[str, int] = {"viewer": 1, "editor": 2, "organizer": 3}


@dataclass(frozen=True)
class TripAccess:
    trip_id: uuid.UUID
    user: User
    role: str
    user_id: uuid.UUID  # use this, not user.id: the user object is expired after authorize


def authorize(session: Session, trip_id: uuid.UUID, user_id: uuid.UUID, min_role: Role) -> str:
    """The caller's role on the trip, or 404 for nonmembers (indistinguishable from a missing
    trip) and 403 below `min_role`. Shared by REST routes, streams, downloads and MCP tools."""
    member = session.get(TripMember, (trip_id, user_id))
    role = member.role if member is not None else None  # read before the rollback expires it
    session.rollback()  # end the read; callers open their own transactions
    if role is None:
        raise not_found("Trip")
    if RANK[role] < RANK[min_role]:
        raise AppError(403, "FORBIDDEN", f"This action requires the {min_role} role.")
    return role


def require_trip_role(min_role: Role) -> Callable[..., TripAccess]:
    def dependency(trip_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> TripAccess:
        user_id = user.id  # read before authorize's rollback expires the user
        role = authorize(session, trip_id, user_id, min_role)
        return TripAccess(trip_id=trip_id, user=user, role=role, user_id=user_id)

    dependency.min_role = min_role  # type: ignore[attr-defined]
    return dependency
