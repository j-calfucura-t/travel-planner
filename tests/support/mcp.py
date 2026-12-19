"""Call the app's MCP endpoint from sync tests, as the built-in assistant does: the official
MCP client over streamable HTTP with a bearer token."""

import json
from typing import Any

import anyio
from mcp import Client

from app.assistant.tokens import BearerAuth


def mcp_url(app_url: str) -> str:
    return f"{app_url}/mcp/"


def list_tools(app_url: str, token: str) -> list[Any]:
    async def go() -> list[Any]:
        async with Client(mcp_url(app_url), auth=BearerAuth(token)) as client:
            return list((await client.list_tools()).tools)

    return anyio.run(go)


def call_tool(app_url: str, token: str, name: str, arguments: dict[str, Any] | None = None) -> Any:
    async def go() -> Any:
        async with Client(mcp_url(app_url), auth=BearerAuth(token)) as client:
            return await client.call_tool(name, arguments or {})

    return anyio.run(go)


def text_of(result: Any) -> str:
    return "".join(getattr(block, "text", "") for block in result.content)


def json_of(result: Any) -> Any:
    assert not result.is_error, text_of(result)
    return json.loads(text_of(result))
