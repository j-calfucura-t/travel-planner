"""Search route. Every {trip_id} route depends on require_trip_role."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from app.auth.deps import SessionDep
from app.providers.deps import ProviderDep
from app.search import service
from app.search.schemas import SearchOut
from app.trips.deps import TripAccess, require_trip_role

router = APIRouter(prefix="/api/trips/{trip_id}", tags=["search"])

Viewer = Annotated[TripAccess, Depends(require_trip_role("viewer"))]


@router.get("/search")
def search(
    access: Viewer,
    session: SessionDep,
    provider: ProviderDep,
    category: Annotated[Literal["transport", "accommodation", "activity"], Query()],
    destination: Annotated[int, Query(ge=0, description="Position of the trip destination")],
) -> SearchOut:
    """Always 200: the status says whether the search was complete, partial, empty or failed."""
    return service.search(session, provider, access.trip_id, category, destination)
