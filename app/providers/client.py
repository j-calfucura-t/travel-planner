"""The only way the app talks to the provider: HTTP, bearer token, explicit timeouts.

Every failure becomes ProviderNotFound or ProviderUnavailable; nothing else escapes.
"""

from datetime import UTC, datetime
from types import TracebackType
from typing import Self
from urllib.parse import quote

import httpx
from pydantic import ValidationError

from app.providers.errors import ProviderNotFound, ProviderUnavailable
from app.providers.schemas import Offer, OfferResult


def _retry_after(response: httpx.Response) -> int | None:
    value = response.headers.get("Retry-After", "")
    return int(value) if value.isdigit() else None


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

    def _get(self, path: str) -> httpx.Response:
        try:
            response = self._http.get(path)
        except httpx.TimeoutException as exc:
            raise ProviderUnavailable("timeout", str(exc) or type(exc).__name__) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailable("unavailable", str(exc) or type(exc).__name__) from exc
        if response.status_code == 404:
            raise ProviderNotFound(path)
        if response.status_code == 429:
            raise ProviderUnavailable("rate_limited", retry_after=_retry_after(response))
        if response.status_code in (401, 403):
            raise ProviderUnavailable("auth", f"HTTP {response.status_code}")
        if response.status_code != 200:
            raise ProviderUnavailable(
                "unavailable", f"HTTP {response.status_code}", retry_after=_retry_after(response)
            )
        return response

    def get_offer(self, offer_id: str) -> OfferResult:
        response = self._get(f"/offers/{quote(offer_id, safe='')}")
        try:
            raw = response.json()
            offer = Offer.model_validate(raw)
        except (ValueError, ValidationError) as exc:
            raise ProviderUnavailable("malformed", f"offer {offer_id}: {exc}") from exc
        if offer.id != offer_id:
            raise ProviderUnavailable("malformed", f"asked for {offer_id}, got {offer.id}")
        return OfferResult(offer=offer, raw=raw, fetched_at=datetime.now(UTC))
