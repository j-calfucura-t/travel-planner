"""The assistant loop. It reaches the application only through MCP: it connects to /mcp with
the acting user's bearer token, lists the tools, and executes every tool call the model makes
through the MCP client. It always stops: when the model answers, or after max_steps rounds."""

import logging
from dataclasses import dataclass, field
from typing import Any, Literal

from mcp import Client

from app.assistant.llm.base import LLMClient, LLMError, Message, ToolSpec, Usage
from app.assistant.tokens import BearerAuth

log = logging.getLogger("app.assistant")
MAX_TOOL_TEXT = 20_000  # characters of one tool result passed back to the model
SUMMARY = 300


@dataclass(frozen=True)
class ToolCallRecord:
    name: str
    arguments: dict[str, Any]
    ok: bool
    summary: str  # the start of the result, or the error


@dataclass
class AgentResult:
    answer: str
    stopped: Literal["answered", "step_limit"]
    model: str
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    transcript: list[Message] = field(default_factory=list)  # full messages, for evals and logs

    @property
    def complete(self) -> bool:
        return self.stopped == "answered"


def _text(result: Any) -> str:
    return "".join(getattr(block, "text", "") for block in result.content)


async def run_agent(
    llm: LLMClient,
    mcp_url: str,
    token: str,
    system: str,
    history: list[Message],
    max_steps: int,
) -> AgentResult:
    result = AgentResult(answer="", stopped="step_limit", model=llm.name)
    failure: LLMError | None = None
    async with Client(mcp_url, auth=BearerAuth(token)) as client:
        try:
            await _loop(client, llm, system, history, max_steps, result)
        except LLMError as exc:
            # Raised after the client closes: inside its task group it would surface as an
            # ExceptionGroup, and callers expect a plain LLMError.
            failure = exc
    if failure is not None:
        raise failure
    if result.stopped == "step_limit":
        result.answer = (
            f"I could not finish within {max_steps} steps, so I have no complete answer. "
            "The lookups I made are listed below; try a narrower question."
        )
    return result


async def _loop(
    client: Client,
    llm: LLMClient,
    system: str,
    history: list[Message],
    max_steps: int,
    result: AgentResult,
) -> None:
    """Model, tool calls through MCP, results back to the model; fills `result` in place."""
    listed = (await client.list_tools()).tools
    tools = [ToolSpec(t.name, t.description or "", dict(t.input_schema)) for t in listed]
    names = {t.name for t in tools}
    messages = result.transcript
    messages.extend(history)
    for _ in range(max_steps):
        reply = await llm.generate(system, messages, tools)
        result.usage += reply.usage
        if not reply.tool_calls:
            result.answer, result.stopped = reply.text or "", "answered"
            return
        messages.append(Message("assistant", reply.text or "", reply.tool_calls))
        for call in reply.tool_calls:
            if call.name not in names:
                text, ok = f"There is no tool named {call.name!r}.", False
            else:
                try:
                    called = await client.call_tool(call.name, call.arguments)
                    text, ok = _text(called), not called.is_error
                except Exception as exc:  # transport failure: report it, keep the loop honest
                    text, ok = f"The tool could not be reached ({type(exc).__name__}).", False
            log.info("assistant tool %s ok=%s args=%s", call.name, ok, call.arguments)
            result.tool_calls.append(ToolCallRecord(call.name, call.arguments, ok, text[:SUMMARY]))
            messages.append(
                Message(
                    "tool",
                    text[:MAX_TOOL_TEXT],
                    tool_call_id=call.id,
                    tool_name=call.name,
                    is_error=not ok,
                )
            )
