"""Document routes. Every {trip_id} route depends on require_trip_role."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.auth.deps import SessionDep
from app.documents import service
from app.documents.schemas import DocumentOut
from app.trips.deps import TripAccess, require_trip_role

router = APIRouter(prefix="/api/trips/{trip_id}/documents", tags=["documents"])

Viewer = Annotated[TripAccess, Depends(require_trip_role("viewer"))]
Editor = Annotated[TripAccess, Depends(require_trip_role("editor"))]


@router.post("", status_code=202)
def request_document(access: Editor, session: SessionDep, response: Response) -> DocumentOut:
    """202 with a new queued document, or 200 with the trip's document for this exact content
    (unless that one failed): asking twice never generates twice."""
    document, created = service.request_document(
        session, access.trip_id, access.user.id, access.role
    )
    if not created:
        response.status_code = 200
    return document


@router.get("")
def list_documents(access: Viewer, session: SessionDep) -> list[DocumentOut]:
    return service.list_documents(session, access.trip_id)


@router.get("/{document_id}")
def get_document(document_id: uuid.UUID, access: Viewer, session: SessionDep) -> DocumentOut:
    return service.get_document(session, access.trip_id, document_id)
