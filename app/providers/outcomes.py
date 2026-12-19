"""What a createBooking call told us. Each kind means something different for the attempt:

- BookingAccepted: the provider accepted the request (201 new, 200 replay); see booking.status.
- BookingRejected: 409/404 in contract shape; no booking was created by this request.
- BookingNotAccepted: 429/503; the contract says no booking was created; safe to replay.
- BookingRequestError: 400/401; our request or configuration is wrong; do not replay blindly.
- BookingUnknown: no trustworthy answer (timeout, dropped connection, 5xx, off-contract body).
  Never proof of rejection: the provider may have accepted it.
"""

from dataclasses import dataclass
from typing import Any

from app.providers.schemas import Booking


@dataclass(frozen=True)
class BookingAccepted:
    booking: Booking
    raw: dict[str, Any]
    http_status: int


@dataclass(frozen=True)
class BookingRejected:
    code: (
        str  # OFFER_CHANGED, OFFER_UNAVAILABLE, IDEMPOTENCY_CONFLICT, REFERENCE_CONFLICT, NOT_FOUND
    )
    message: str
    http_status: int
    request_id: str | None


@dataclass(frozen=True)
class BookingNotAccepted:
    http_status: int
    retry_after: int | None
    request_id: str | None


@dataclass(frozen=True)
class BookingRequestError:
    http_status: int
    code: str | None
    request_id: str | None


@dataclass(frozen=True)
class BookingUnknown:
    detail: str
    http_status: int | None = None
    request_id: str | None = None


CreateOutcome = (
    BookingAccepted | BookingRejected | BookingNotAccepted | BookingRequestError | BookingUnknown
)
