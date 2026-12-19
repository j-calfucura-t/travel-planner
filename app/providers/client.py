"""The only way the app talks to the provider: HTTP, bearer token, explicit timeouts.

Every failure becomes ProviderNotFound or ProviderUnavailable; nothing else escapes.
Failures are logged with the HTTP status, the provider's error code and its requestId.
"""

import logging
from datetime import UTC, datetime
from types import TracebackType
from typing import Self
from urllib.parse import quote

import httpx
from pydantic import ValidationError

from app.providers.errors import ProviderNotFound, ProviderUnavailable, UnavailableReason
from app.providers.schemas import Error, Offer, OfferResult

log = logging.getLogger("app.providers")
MAX_RETRY_AFTER_SECONDS = 60  # never ask users to wait longer than this, whatever the header says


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
        try:
            response = self._http.get(path)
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
        raise self._fail(path, "unavailable", response, f"HTTP {status}")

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
