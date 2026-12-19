"""The booking attempt state machine. Pure: no IO.

An attempt's status only moves forward on evidence. Provider outcomes (confirmed, failed) and
proven rejections never change again. A provider answer to a *replay* that was not processed
(429/503/400/401/timeout) says nothing about the original request, so an uncertain attempt
stays uncertain until the provider shows us a booking or a rejection.
"""

from dataclasses import dataclass
from typing import Literal

Status = Literal[
    "requesting",  # attempt committed; the provider call is in flight (or the caller died)
    "pending",  # provider accepted it; outcome pending
    "confirmed",  # provider confirmed it
    "failed",  # provider accepted the request and then declined it
    "rejected_changed",  # provider refused: terms changed; nothing booked
    "rejected_unavailable",  # provider refused: offer unavailable or gone; nothing booked
    "not_accepted",  # provider was busy (429/503) before any answer; nothing booked; retrying
    "failed_request",  # provider refused our request (400/401); nothing booked
    "unknown",  # no trustworthy answer; the provider may have booked it; reconciling
    "unresolved",  # still uncertain after repeated checks; never treated as failed or booked
]
ObservationKind = Literal[
    "accepted",
    "rejected_changed",
    "rejected_unavailable",
    "conflict",
    "not_accepted",
    "request_error",
    "unknown",
]

STATUSES: frozenset[str] = frozenset(Status.__args__)  # type: ignore[attr-defined]
# Active: a provider booking exists or may exist. Blocks a second attempt and item removal.
ACTIVE: frozenset[str] = frozenset(
    {"requesting", "pending", "unknown", "not_accepted", "unresolved", "confirmed"}
)
# Closed: nothing was booked (or the provider declined). A new intent may start.
CLOSED: frozenset[str] = frozenset(
    {"failed", "rejected_changed", "rejected_unavailable", "failed_request"}
)
FINAL: frozenset[str] = CLOSED | {"confirmed"}
UNCERTAIN: frozenset[str] = frozenset({"requesting", "unknown", "unresolved"})


@dataclass(frozen=True)
class Observation:
    kind: ObservationKind
    provider_status: Literal["pending", "confirmed", "failed"] | None = None


def next_status(current: str, seen: Observation) -> str:
    if current in FINAL:
        return current
    if seen.kind == "accepted":
        assert seen.provider_status is not None
        return seen.provider_status
    if current == "pending":  # the provider has a booking; only its status can change ours
        return current
    if seen.kind in ("rejected_changed", "rejected_unavailable"):
        # The contract resolves the idempotency key before checking terms, so a rejection of
        # this key proves no booking was accepted for it, even after an earlier lost response.
        return seen.kind
    if seen.kind == "conflict":  # someone holds this key/reference: look it up and adopt it
        return "unresolved" if current == "unresolved" else "unknown"
    if current in ("unknown", "unresolved"):
        return current  # this answer was about a replay that was not processed
    if seen.kind == "not_accepted":
        return "not_accepted"
    if seen.kind == "request_error":
        return "failed_request"
    return "unknown"


MEANING: dict[str, str] = {
    "requesting": "Sending the booking request to the provider.",
    "pending": "The provider accepted the request; the booking is not confirmed yet.",
    "confirmed": "Booked. The price shown is the accepted price.",
    "failed": "The provider declined this booking. Nothing was booked.",
    "rejected_changed": "The price or terms changed before booking. Nothing was booked.",
    "rejected_unavailable": "This option is no longer available. Nothing was booked.",
    "not_accepted": "The provider was busy and did not take the request. Nothing is booked yet.",
    "failed_request": "The provider refused the request (a configuration problem). "
    "Nothing was booked.",
    "unknown": "We did not get an answer, so we do not know yet whether it was booked. "
    "It is neither booked nor failed until we check.",
    "unresolved": "Still uncertain after repeated checks. It may or may not be booked.",
}
NEXT_STEPS: dict[str, list[str]] = {
    "requesting": ["Wait a moment; the status updates by itself."],
    "pending": ["Nothing to do: we check with the provider automatically."],
    "confirmed": [],
    "failed": ["Choose another option, or review this one and request it again."],
    "rejected_changed": ["Review the new terms and confirm them to request again."],
    "rejected_unavailable": ["Choose another option."],
    "not_accepted": [
        "Nothing to do: we retry the same request automatically, so it cannot be booked twice."
    ],
    "failed_request": ["Contact support; retrying will not help until the problem is fixed."],
    "unknown": [
        "Nothing to do: we are checking with the provider. Do not book this option elsewhere yet."
    ],
    "unresolved": ["Use 'Check again', or contact the provider with the booking reference."],
}
