"""Provider failures as domain errors. Callers decide what each one means for the user."""

from typing import Literal

UnavailableReason = Literal[
    "timeout", "unavailable", "rate_limited", "auth", "malformed", "bad_request"
]


class ProviderError(Exception):
    """Base class: anything that went wrong talking to the provider."""


class ProviderNotFound(ProviderError):
    """The provider answered 404: the resource does not exist."""


class ProviderUnavailable(ProviderError):
    """No usable answer: provider slow, down, rate limiting, refusing us or off contract."""

    def __init__(
        self,
        reason: UnavailableReason,
        detail: str = "",
        retry_after: int | None = None,
        request_id: str | None = None,
    ) -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason: UnavailableReason = reason
        self.retry_after = retry_after
        self.request_id = request_id  # the provider's requestId, when its body carried one
