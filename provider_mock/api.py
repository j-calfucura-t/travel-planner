"""Public contract routes under /v1 (docs/assignment/openAPI.json)."""

import time
from collections.abc import Callable, Iterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session
from starlette.types import Receive, Scope, Send

from provider_mock import faults, service
from provider_mock.config import Settings
from provider_mock.errors import ProviderError, bad_request, not_found
from provider_mock.faults import Fault
from provider_mock.schemas import CreateBookingRequest, SearchRequest

router = APIRouter(prefix="/v1")


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.sessions() as session:
        yield session


def authenticate(request: Request) -> str:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    caller = get_settings(request).callers_by_token().get(token.strip())
    if scheme.lower() != "bearer" or caller is None:
        raise ProviderError(401, "UNAUTHORIZED", "The provider token is missing or invalid.")
    return caller


async def raw_body(request: Request) -> bytes:
    return await request.body()


SessionDep = Annotated[Session, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
Caller = Annotated[str, Depends(authenticate)]
RawBody = Annotated[bytes, Depends(raw_body)]


def parse_body[M: BaseModel](model: type[M], raw: bytes) -> M:
    try:
        return model.model_validate_json(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"]) or "body"
        raise bad_request(f"Invalid request body at {where}: {first['msg']}") from exc


def check_header_identifier(name: str, value: str | None) -> str:
    if value is None or not 1 <= len(value) <= 128:
        raise bad_request(f"{name} must be between 1 and 128 characters.")
    return value


def check_path_identifier(value: str) -> str:
    """GET operations define no 400 response: an impossible identifier is just not visible."""
    if not 1 <= len(value) <= 128:
        raise not_found()
    return value


def json_response(body: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(status_code=status, content=body)


def operation_fault(operation: str) -> Callable[..., Fault | None]:
    """Apply an injected whole-operation fault. Runs after authentication.

    503 and 429 are raised before any work, so they never create a booking. The
    commit_then_* modes are returned to the endpoint, which applies them after its commit.
    """

    def dependency(caller: Caller, session: SessionDep) -> Fault | None:
        fault = faults.consume_operation_fault(session, operation)
        if fault is None:
            return None
        if fault.mode == "unavailable":
            raise ProviderError(
                503,
                "PROVIDER_UNAVAILABLE",
                "The requested provider operation is temporarily unavailable.",
            )
        if fault.mode == "rate_limit":
            raise ProviderError(
                429,
                "RATE_LIMITED",
                "The provider rate limit was reached.",
                {"Retry-After": str(fault.retry_after)},
            )
        if fault.mode == "delay":
            time.sleep(fault.delay_ms / 1000)
            return None
        return fault

    return dependency


class ResetAfterCommitResponse(Response):
    """Simulates a lost response: headers and part of the body, then the connection drops."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": 201,
                "headers": [(b"content-type", b"application/json"), (b"content-length", b"4096")],
            }
        )
        await send({"type": "http.response.body", "body": b'{"id":', "more_body": True})
        raise ConnectionAbortedError("simulated lost response after commit (fault injection)")


@router.post("/offers/search")
def search_offers(
    caller: Caller,
    session: SessionDep,
    settings: SettingsDep,
    raw: RawBody,
    _: Annotated[Fault | None, Depends(operation_fault("searchOffers"))],
) -> JSONResponse:
    req = parse_body(SearchRequest, raw)
    return json_response(service.search_offers(session, req, settings))


@router.get("/offers/{offer_id}")
def get_offer(
    offer_id: str,
    caller: Caller,
    session: SessionDep,
    settings: SettingsDep,
    _: Annotated[Fault | None, Depends(operation_fault("getOffer"))],
) -> JSONResponse:
    check_path_identifier(offer_id)
    return json_response(service.get_offer(session, offer_id, settings))


@router.post("/bookings")
def create_booking(
    request: Request,
    caller: Caller,
    session: SessionDep,
    raw: RawBody,
    fault: Annotated[Fault | None, Depends(operation_fault("createBooking"))],
) -> Response:
    key = check_header_identifier("Idempotency-Key", request.headers.get("idempotency-key"))
    req = parse_body(CreateBookingRequest, raw)
    body, status = service.create_booking(session, caller, key, req)
    if fault is not None and fault.mode == "commit_then_reset":
        return ResetAfterCommitResponse()
    if fault is not None and fault.mode == "commit_then_hang":
        time.sleep(fault.delay_ms / 1000)
    return json_response(body, status)


# Declared before /bookings/{booking_id} so the literal segment always wins.
@router.get("/bookings/by-reference/{client_reference}")
def get_booking_by_reference(
    client_reference: str,
    caller: Caller,
    session: SessionDep,
    _: Annotated[Fault | None, Depends(operation_fault("getBookingByReference"))],
) -> JSONResponse:
    check_path_identifier(client_reference)
    return json_response(service.get_booking_by_reference(session, caller, client_reference))


@router.get("/bookings/{booking_id}")
def get_booking(
    booking_id: str,
    caller: Caller,
    session: SessionDep,
    _: Annotated[Fault | None, Depends(operation_fault("getBooking"))],
) -> JSONResponse:
    check_path_identifier(booking_id)
    return json_response(service.get_booking(session, caller, booking_id))
