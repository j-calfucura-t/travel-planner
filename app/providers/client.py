"""The only way the app talks to the provider: HTTP, bearer token, explicit timeouts.

Every failure becomes ProviderNotFound or ProviderUnavailable; nothing else escapes.
Failures are logged with the HTTP status, the provider's error code and its requestId.
"""

import json
import logging
from datetime import UTC, date, datetime
from decimal import Decimal
from types import TracebackType
from typing import Any, Self
from urllib.parse import quote

import httpx
from pydantic import ValidationError

from app.providers.errors import ProviderNotFound, ProviderUnavailable, UnavailableReason
from app.providers.outcomes import (
    BookingAccepted,
    BookingNotAccepted,
    BookingRejected,
    BookingRequestError,
    BookingUnknown,
    CreateOutcome,
)
from app.providers.schemas import (
    Booking,
    BookingResult,
    Error,
    Offer,
    OfferResult,
    SearchResult,
)

log = logging.getLogger("app.providers")
MAX_RETRY_AFTER_SECONDS = 60  # never ask users to wait longer than this, whatever the header says
REJECTION_CODES = {
    "OFFER_CHANGED",
    "OFFER_UNAVAILABLE",
    "IDEMPOTENCY_CONFLICT",
    "REFERENCE_CONFLICT",
}


def encode_booking_request(
    *, client_reference: str, offer_id: str, expected_revision: str, expected_price: Decimal
) -> str:
    """The contract's CreateBookingRequest as the exact text to persist and (re)send.

    Canonical (sorted keys, no spaces) so the same intent always produces the same bytes."""
    if expected_price.as_tuple().exponent != -2 or expected_price < 0:
        raise ValueError(f"expected_price must be non-negative whole cents, got {expected_price}")
    body = {
        "clientReference": client_reference,
        "offerId": offer_id,
        "expectedOfferRevision": expected_revision,
        "expectedPrice": {"amount": f"{expected_price:.2f}", "currency": "USD"},
    }
    return json.dumps(body, sort_keys=True, separators=(",", ":"))


def _retry_after(response: httpx.Response) -> int | None:
    value = response.headers.get("Retry-After", "")
    return min(int(value), MAX_RETRY_AFTER_SECONDS) if value.isdigit() else None


def _error_body(response: httpx.Response) -> Error | None:
    try:
        return Error.model_validate_json(response.content)
    except ValidationError:
        return None


def _segment(value: str) -> str:
    """One percent-encoded path segment. '.' and '..' would be collapsed by URL resolution
    into another resource, so they can never name a provider resource."""
    if value in (".", ".."):
        raise ProviderNotFound(value)
    return quote(value, safe="")


class ProviderClient:
    def __init__(
        self,
        *,
        base_url: str,
        token: str,
        connect_timeout: float,
        read_timeout: float,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            timeout=httpx.Timeout(read_timeout, connect=connect_timeout),
            transport=transport,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def _fail(
        self, path: str, reason: UnavailableReason, response: httpx.Response | None, detail: str
    ) -> ProviderUnavailable:
        error = _error_body(response) if response is not None else None
        request_id = error.request_id if error else None
        log.warning(
            "provider GET %s failed: reason=%s status=%s code=%s requestId=%s detail=%s",
            path,
            reason,
            response.status_code if response is not None else "-",
            error.code if error else "-",
            request_id or "-",
            detail,
        )
        return ProviderUnavailable(
            reason,
            detail,
            retry_after=_retry_after(response) if response is not None else None,
            request_id=request_id,
        )

    def _get(self, path: str) -> httpx.Response:
        return self._request("GET", path)

    def _request(
        self, method: str, path: str, json_body: dict[str, Any] | None = None
    ) -> httpx.Response:
        """A read-like call: 200 or a domain error. (createBooking has its own mapping.)"""
        try:
            response = self._http.request(method, path, json=json_body)
        except httpx.TimeoutException as exc:
            raise self._fail(path, "timeout", None, str(exc) or type(exc).__name__) from exc
        except httpx.HTTPError as exc:
            raise self._fail(path, "unavailable", None, str(exc) or type(exc).__name__) from exc
        status = response.status_code
        if status == 200:
            return response
        if status == 404:
            error = _error_body(response)
            if error is not None and error.code == "NOT_FOUND":
                raise ProviderNotFound(path)
            raise self._fail(path, "unavailable", response, "404 without a contract NOT_FOUND")
        if status == 429:
            raise self._fail(path, "rate_limited", response, "HTTP 429")
        if status in (401, 403):
            raise self._fail(path, "auth", response, f"HTTP {status}")
        if status == 400:  # we built the request, so this is our bug
            raise self._fail(path, "bad_request", response, "HTTP 400")
        raise self._fail(path, "unavailable", response, f"HTTP {status}")

    def search_offers(
        self,
        *,
        category: str,
        destination: str,
        starts_on: date,
        ends_on: date,
        travelers: int,
        origin: str | None = None,
    ) -> SearchResult:
        """POST /offers/search. 200 (complete, partial or empty) returns the parsed result;
        no successful supplier (503/429), a timeout or an off-contract body raises."""
        path = "/offers/search"
        body: dict[str, Any] = {
            "category": category,
            "destination": destination,
            "startsOn": starts_on.isoformat(),
            "endsOn": ends_on.isoformat(),
            "travelers": travelers,
        }
        if origin is not None:  # never send nulls: absent fields are omitted
            body["origin"] = origin
        response = self._request("POST", path, body)
        try:
            return SearchResult.model_validate_json(response.content)
        except ValidationError as exc:
            raise self._fail(path, "malformed", response, str(exc)) from exc

    def _booking(self, path: str, response: httpx.Response, reference: str | None) -> BookingResult:
        try:
            raw = response.json()
            booking = Booking.model_validate(raw)
        except (ValueError, ValidationError) as exc:
            raise self._fail(path, "malformed", response, str(exc)) from exc
        if reference is not None and booking.client_reference != reference:
            raise self._fail(
                path,
                "malformed",
                response,
                f"asked for {reference}, got {booking.client_reference}",
            )
        return BookingResult(booking=booking, raw=raw)

    def get_booking_by_reference(self, client_reference: str) -> BookingResult:
        path = f"/bookings/by-reference/{_segment(client_reference)}"
        return self._booking(path, self._get(path), client_reference)

    def get_booking(self, booking_id: str) -> BookingResult:
        path = f"/bookings/{_segment(booking_id)}"
        result = self._booking(path, self._get(path), None)
        if result.booking.id != booking_id:
            raise self._fail(
                path, "malformed", None, f"asked for {booking_id}, got {result.booking.id}"
            )
        return result

    def create_booking(self, idempotency_key: str, body: str) -> CreateOutcome:
        """POST /bookings with the exact persisted body. Never raises for provider behavior:
        every answer, or the lack of one, is returned as an outcome."""
        path = "/bookings"
        reference = json.loads(body)["clientReference"]
        try:
            response = self._http.post(
                path,
                content=body.encode(),
                headers={"Idempotency-Key": idempotency_key, "Content-Type": "application/json"},
            )
        except httpx.HTTPError as exc:  # timeouts, resets, refused: the request may have landed
            detail = f"{type(exc).__name__}: {exc}"
            log.warning("provider POST %s ref=%s outcome unknown: %s", path, reference, detail)
            return BookingUnknown(detail)

        status = response.status_code
        error = _error_body(response)
        request_id = error.request_id if error else None
        if status in (200, 201):
            try:
                result = self._booking(path, response, reference)
            except ProviderUnavailable as exc:
                return BookingUnknown(f"off-contract {status} body: {exc}", status, request_id)
            return BookingAccepted(result.booking, result.raw, status)
        log.warning(
            "provider POST %s ref=%s status=%s code=%s requestId=%s",
            path,
            reference,
            status,
            error.code if error else "-",
            request_id or "-",
        )
        if status == 409 and error is not None and error.code in REJECTION_CODES:
            return BookingRejected(error.code, error.message, status, request_id)
        if status == 404 and error is not None and error.code == "NOT_FOUND":
            return BookingRejected("NOT_FOUND", error.message, status, request_id)
        if status in (429, 503):
            return BookingNotAccepted(status, _retry_after(response), request_id)
        if status in (400, 401):
            return BookingRequestError(status, error.code if error else None, request_id)
        return BookingUnknown(f"HTTP {status} outside the contract", status, request_id)

    def get_offer(self, offer_id: str) -> OfferResult:
        path = f"/offers/{_segment(offer_id)}"
        response = self._get(path)
        try:
            raw = response.json()
            offer = Offer.model_validate(raw)
        except (ValueError, ValidationError) as exc:
            raise self._fail(path, "malformed", response, str(exc)) from exc
        if offer.id != offer_id:
            raise self._fail(path, "malformed", response, f"asked for {offer_id}, got {offer.id}")
        return OfferResult(offer=offer, raw=raw, fetched_at=datetime.now(UTC))
