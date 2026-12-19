"""One provider client per app process (shared connection pool), injected into routes."""

from typing import Annotated

from fastapi import Depends, Request

from app.config import Settings
from app.providers.client import ProviderClient


def make_provider_client(settings: Settings) -> ProviderClient:
    return ProviderClient(
        base_url=settings.provider_base_url,
        token=settings.provider_token,
        connect_timeout=settings.provider_connect_timeout_seconds,
        read_timeout=settings.provider_read_timeout_seconds,
    )


def get_provider(request: Request) -> ProviderClient:
    client: ProviderClient = request.app.state.provider
    return client


ProviderDep = Annotated[ProviderClient, Depends(get_provider)]
