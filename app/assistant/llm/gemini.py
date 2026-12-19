"""Gemini through google-genai. Automatic function calling is off: the assistant's own loop
executes every tool call through MCP. Tool schemas are reduced to the subset Gemini accepts."""

import uuid
from typing import Any

from google import genai
from google.genai import errors, types

from app.assistant.llm.base import LLMError, Message, Reply, ToolCall, ToolSpec, Usage

# JSON Schema keywords Gemini's function declarations understand; everything else is dropped.
KEEP = {
    "type",
    "description",
    "enum",
    "properties",
    "required",
    "items",
    "minimum",
    "maximum",
    "format",
    "nullable",
}


def to_gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key not in KEEP:
            continue
        if key == "properties":
            out[key] = {name: to_gemini_schema(sub) for name, sub in value.items()}
        elif key == "items" and isinstance(value, dict):
            out[key] = to_gemini_schema(value)
        else:
            out[key] = value
    return out


def to_contents(messages: list[Message]) -> list[types.Content]:
    contents: list[types.Content] = []
    for m in messages:
        if m.role == "user":
            contents.append(types.Content(role="user", parts=[types.Part.from_text(text=m.text)]))
        elif m.role == "assistant":
            parts = [types.Part.from_text(text=m.text)] if m.text else []
            parts += [
                types.Part(
                    function_call=types.FunctionCall(id=c.id, name=c.name, args=c.arguments),
                    thought_signature=c.signature,
                )
                for c in m.tool_calls
            ]
            contents.append(types.Content(role="model", parts=parts))
        else:
            response = {"error": m.text} if m.is_error else {"result": m.text}
            part = types.Part.from_function_response(
                name=m.tool_name or "", response=response, id=m.tool_call_id
            )
            contents.append(types.Content(role="user", parts=[part]))
    return contents


def reply_from(response: types.GenerateContentResponse) -> Reply:
    # Read function calls from the parts, not response.function_calls: the part also carries
    # the thought_signature that Gemini 3 requires back on the next turn.
    parts = []
    if response.candidates and response.candidates[0].content:
        parts = response.candidates[0].content.parts or []
    calls = tuple(
        ToolCall(
            p.function_call.id or f"call-{uuid.uuid4().hex[:8]}",
            p.function_call.name or "",
            dict(p.function_call.args or {}),
            signature=p.thought_signature,
        )
        for p in parts
        if p.function_call
    )
    usage = response.usage_metadata
    return Reply(
        text=None if calls else (response.text or ""),
        tool_calls=calls,
        usage=Usage(
            (usage.prompt_token_count or 0) if usage else 0,
            (usage.candidates_token_count or 0) if usage else 0,
        ),
    )


class GeminiLLM:
    name = "gemini"

    def __init__(self, api_key: str, model: str, timeout_seconds: float) -> None:
        if not api_key:
            raise LLMError("not_configured", "GEMINI_API_KEY is not set.")
        self.model = model
        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=int(timeout_seconds * 1000)),
        )

    async def generate(self, system: str, messages: list[Message], tools: list[ToolSpec]) -> Reply:
        config = types.GenerateContentConfig(
            system_instruction=system,
            temperature=0,
            tools=[
                types.Tool(
                    function_declarations=[
                        types.FunctionDeclaration(
                            name=t.name,
                            description=t.description,
                            parameters_json_schema=to_gemini_schema(t.parameters),
                        )
                        for t in tools
                    ]
                )
            ],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        try:
            response = await self.client.aio.models.generate_content(
                model=self.model, contents=to_contents(messages), config=config
            )
        except errors.APIError as exc:
            if exc.code == 429:
                raise LLMError(
                    "rate_limited", "The model is rate limited.", retry_after=30
                ) from exc
            raise LLMError("unavailable", f"The model failed (HTTP {exc.code}).") from exc
        except Exception as exc:  # network errors, timeouts
            raise LLMError(
                "unavailable", f"The model could not be reached ({type(exc).__name__})."
            ) from exc
        return reply_from(response)
