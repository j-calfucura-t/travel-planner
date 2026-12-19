"""Itinerary routes. Every {trip_id} route depends on require_trip_role."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.auth.deps import SessionDep
from app.itinerary import service
from app.itinerary.schemas import AddItemIn, ItineraryOut, ReorderIn
from app.providers.deps import ProviderDep
from app.trips.deps import TripAccess, require_trip_role

router = APIRouter(prefix="/api/trips/{trip_id}/itinerary", tags=["itinerary"])

Viewer = Annotated[TripAccess, Depends(require_trip_role("viewer"))]
Editor = Annotated[TripAccess, Depends(require_trip_role("editor"))]


@router.get("")
def get_itinerary(access: Viewer, session: SessionDep) -> ItineraryOut:
    return service.itinerary_view(session, access.trip_id)


@router.post("/items", status_code=201)
def add_item(
    body: AddItemIn, access: Editor, session: SessionDep, provider: ProviderDep
) -> ItineraryOut:
    fetched = service.fetch_offer(provider, body.offer_id)  # before any transaction
    return service.add_item(session, access.trip_id, access.user.id, body.expected_version, fetched)


@router.delete("/items/{item_id}")
def remove_item(
    item_id: uuid.UUID,
    access: Editor,
    session: SessionDep,
    expected_version: Annotated[int, Query(ge=1)],
) -> ItineraryOut:
    return service.remove_item(session, access.trip_id, item_id, expected_version)


@router.put("/order")
def reorder_items(body: ReorderIn, access: Editor, session: SessionDep) -> ItineraryOut:
    return service.reorder_items(session, access.trip_id, body.expected_version, body.item_ids)
