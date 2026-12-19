"""Short-lived bearer tokens for the MCP endpoint, minted for the acting user.

Signed with the app secret under their own salt (a session cookie is not a valid token), naming
the user and a scope; read-only tools require scope `mcp:read`. Expiry is inside the signed
payload."""

import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import httpx2
from itsdangerous import BadSignature, URLSafeSerializer
from mcp.server.auth.provider import AccessToken

from app.config import Settings

SALT = "mcp-token-v1"
READ_SCOPE = "mcp:read"
CLIENT_ID = "travel-planner-assistant"


def _serializer(settings: Settings) -> URLSafeSerializer:
    return URLSafeSerializer(settings.session_secret, salt=SALT)


def mint(
    settings: Settings,
    user_id: uuid.UUID,
    *,
    scope: str = READ_SCOPE,
    now: datetime | None = None,
) -> str:
    expires = (now or datetime.now(UTC)) + timedelta(seconds=settings.mcp_token_seconds)
    payload = {"sub": str(user_id), "scope": scope, "exp": int(expires.timestamp())}
    return str(_serializer(settings).dumps(payload))


def verify(settings: Settings, token: str) -> AccessToken | None:
    try:
        payload = _serializer(settings).loads(token)
    except BadSignature:
        return None
    if not isinstance(payload, dict) or {"sub", "scope", "exp"} - payload.keys():
        return None
    if int(payload["exp"]) <= int(datetime.now(UTC).timestamp()):
        return None
    try:
        subject = str(uuid.UUID(str(payload["sub"])))
    except ValueError:
        return None
    return AccessToken(
        token=token,
        client_id=CLIENT_ID,
        scopes=[str(payload["scope"])],
        expires_at=int(payload["exp"]),
        subject=subject,
    )


class Verifier:
    """The MCP SDK's TokenVerifier for these tokens."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def verify_token(self, token: str) -> AccessToken | None:
        return verify(self.settings, token)


class BearerAuth(httpx2.Auth):
    """Sends the token on every MCP request (used by the assistant's MCP client)."""

    def __init__(self, token: str) -> None:
        self.token = token

    def auth_flow(self, request: httpx2.Request) -> Generator[httpx2.Request, httpx2.Response]:
        request.headers["Authorization"] = f"Bearer {self.token}"
        yield request
