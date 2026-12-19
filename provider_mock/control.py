"""Fault injection and fixture control. Outside the public contract; tests and demos only.

Mounted only when MOCK_CONTROL_ENABLED=true and protected by X-Control-Token.
Application code must never call these routes.
"""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from provider_mock import catalog, clock, service
from provider_mock.api import SessionDep, SettingsDep, get_settings
from provider_mock.errors import ProviderError, not_found
from provider_mock.models import BookingRow, OfferRow, OperationFaultRow, SupplierFaultRow
from provider_mock.schemas import AMOUNT_PATTERN


def require_control_token(request: Request) -> None:
    if request.headers.get("x-control-token") != get_settings(request).control_token:
        raise ProviderError(401, "UNAUTHORIZED", "Control token missing or invalid.")


router = APIRouter(prefix="/_control", dependencies=[Depends(require_control_token)])


class ControlModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClockSet(ControlModel):
    now: datetime
    frozen: bool = True


class ClockAdvance(ControlModel):
    seconds: float


class OfferPatch(ControlModel):
    price: Annotated[str, Field(pattern=AMOUNT_PATTERN)] | None = None
    available: bool | None = None
    inventory: int | None = Field(default=None, ge=0)
    validForSeconds: int | None = Field(default=None, ge=0)


class OutcomeSet(ControlModel):
    status: Literal["confirmed", "failed", "pending"]
    resolvesTo: Literal["confirmed", "failed"] | None = None
    pendingSeconds: int = Field(default=0, ge=0)
    failureCode: str | None = None
    failureMessage: str | None = None


OPERATIONS = {"searchOffers", "getOffer", "createBooking", "getBookingByReference", "getBooking"}


class SupplierFaultSet(ControlModel):
    mode: Literal["ok", "fail", "rate_limit", "slow"]
    delayMs: int = Field(default=0, ge=0)
    retryAfter: int = Field(default=1, ge=1)
    count: int | None = Field(default=None, ge=1)  # None = until cleared


class OperationFaultSet(ControlModel):
    mode: Literal["unavailable", "rate_limit", "delay", "commit_then_hang", "commit_then_reset"]
    delayMs: int = Field(default=0, ge=0)
    retryAfter: int = Field(default=1, ge=1)
    count: int | None = Field(default=None, ge=1)


def _clock_view(session: Session) -> dict[str, Any]:
    return {"now": service.iso_utc(clock.now(session))}


def _offer(session: Session, offer_id: str) -> OfferRow:
    row = session.get(OfferRow, offer_id)
    if row is None:
        raise not_found()
    return row


@router.post("/reset")
def reset(session: SessionDep, settings: SettingsDep) -> dict[str, Any]:
    service.reset_dataset(session, settings)
    return {"reset": True, **_clock_view(session)}


@router.get("/clock")
def get_clock(session: SessionDep) -> dict[str, Any]:
    return _clock_view(session)


@router.put("/clock")
def set_clock(body: ClockSet, session: SessionDep) -> dict[str, Any]:
    if body.now.tzinfo is None:
        raise ProviderError(400, "BAD_REQUEST", "now must include a timezone offset.")
    clock.set_time(session, body.now, body.frozen)
    session.commit()
    return _clock_view(session)


@router.post("/clock/advance")
def advance_clock(body: ClockAdvance, session: SessionDep) -> dict[str, Any]:
    clock.advance(session, body.seconds)
    session.commit()
    return _clock_view(session)


@router.put("/offers/{offer_id}")
def patch_offer(
    offer_id: str, body: OfferPatch, session: SessionDep, settings: SettingsDep
) -> dict[str, Any]:
    """Change quoted terms. Any change bumps the revision and restarts validity."""
    row = _offer(session, offer_id)
    if body.price is not None:
        row.price = Decimal(body.price)
    if body.inventory is not None:
        row.inventory = body.inventory
        row.available = body.inventory > 0
    if body.available is not None:
        row.available = body.available
    validity = body.validForSeconds
    if validity is None:
        validity = settings.quote_validity_seconds
    row.valid_until = clock.now(session) + timedelta(seconds=validity)
    row.revision_no += 1
    session.commit()
    return service.offer_to_contract(row)


@router.put("/offers/{offer_id}/outcome")
def set_outcome(offer_id: str, body: OutcomeSet, session: SessionDep) -> dict[str, Any]:
    """Outcome for bookings accepted from now on. Existing bookings are unaffected."""
    row = _offer(session, offer_id)
    row.outcome_status = body.status
    row.outcome_resolves_to = body.resolvesTo
    row.outcome_pending_seconds = body.pendingSeconds
    row.outcome_failure_code = body.failureCode
    row.outcome_failure_message = body.failureMessage
    session.commit()
    return {"offerId": offer_id, **body.model_dump()}


@router.get("/bookings")
def list_bookings(session: SessionDep) -> list[dict[str, Any]]:
    rows = session.scalars(select(BookingRow).order_by(BookingRow.created_at, BookingRow.id))
    return [
        {
            "id": r.id,
            "caller": r.caller,
            "clientReference": r.client_reference,
            "offerId": r.offer_id,
            "status": r.status,
        }
        for r in rows
    ]


@router.put("/suppliers/{provider_id}")
def set_supplier_fault(
    provider_id: str, body: SupplierFaultSet, session: SessionDep
) -> dict[str, Any]:
    if provider_id not in catalog.suppliers():
        raise not_found()
    row = session.get(SupplierFaultRow, provider_id) or SupplierFaultRow(provider_id=provider_id)
    row.mode, row.delay_ms, row.retry_after = body.mode, body.delayMs, body.retryAfter
    row.remaining = body.count
    session.merge(row)
    session.commit()
    return {"providerId": provider_id, **body.model_dump()}


@router.put("/operations/{operation}")
def set_operation_fault(
    operation: str, body: OperationFaultSet, session: SessionDep
) -> dict[str, Any]:
    if operation not in OPERATIONS:
        raise not_found()
    if body.mode.startswith("commit_then") and operation != "createBooking":
        raise ProviderError(400, "BAD_REQUEST", f"{body.mode} applies to createBooking only.")
    row = session.get(OperationFaultRow, operation) or OperationFaultRow(operation=operation)
    row.mode, row.delay_ms, row.retry_after = body.mode, body.delayMs, body.retryAfter
    row.remaining = body.count
    session.merge(row)
    session.commit()
    return {"operation": operation, **body.model_dump()}


@router.delete("/faults")
def clear_faults(session: SessionDep) -> dict[str, Any]:
    session.execute(delete(SupplierFaultRow))
    session.execute(delete(OperationFaultRow))
    session.commit()
    return {"cleared": True}
