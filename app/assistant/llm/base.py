"""The model interface the assistant loop talks to. Provider-neutral: messages, tool specs
(from MCP discovery), tool calls and token usage. Implementations: gemini (real), fake
(deterministic, for tests and key-less demos)."""

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Role = Literal["user", "assistant", "tool"]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema, as MCP lists it


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    # Provider-opaque bytes that must go back with this call on the next turn
    # (Gemini's thought_signature). Never inspected.
    signature: bytes | None = None


@dataclass(frozen=True)
class Message:
    role: Role
    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None  # role "tool": which call this answers
    tool_name: str | None = None
    is_error: bool = False  # role "tool": the call failed; text says why


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens, self.output_tokens + other.output_tokens
        )


@dataclass(frozen=True)
class Reply:
    text: str | None
    tool_calls: tuple[ToolCall, ...] = ()
    usage: Usage = field(default_factory=Usage)


class LLMError(Exception):
    """The model could not answer. reason: not_configured, rate_limited, unavailable, bad_reply."""

    def __init__(self, reason: str, message: str, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.retry_after = retry_after


class LLMClient(Protocol):
    name: str

    async def generate(
        self, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> Reply: ...
