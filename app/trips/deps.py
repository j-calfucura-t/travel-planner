"""The single trip authorization dependency used by every trip-scoped route.

Nonmembers get 404 (indistinguishable from a trip that does not exist); members without
the required role get 403. Each dependency carries `min_role` so tests can verify that every
`{trip_id}` route declares one.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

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


def require_trip_role(min_role: Role) -> Callable[..., TripAccess]:
    def dependency(trip_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> TripAccess:
        member = session.get(TripMember, (trip_id, user.id))
        session.rollback()  # end the read; handlers open their own transactions
        if member is None:
            raise not_found("Trip")
        if RANK[member.role] < RANK[min_role]:
            raise AppError(403, "FORBIDDEN", f"This action requires the {min_role} role.")
        return TripAccess(trip_id=trip_id, user=user, role=member.role)

    dependency.min_role = min_role  # type: ignore[attr-defined]
    return dependency
