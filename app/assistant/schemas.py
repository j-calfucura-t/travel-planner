"""Assistant API shapes."""

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

NOTICE = (
    "The assistant is read-only: it does not book or change your trip. Prices are quotes from "
    "its lookups and can change before booking."
)


class TurnIn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class AssistantIn(BaseModel):
    messages: list[TurnIn] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def _ends_with_user(self) -> "AssistantIn":
        if self.messages[-1].role != "user":
            raise ValueError("the last message must be the user's")
        return self


class ToolCallOut(BaseModel):
    name: str
    arguments: dict[str, Any]
    ok: bool
    summary: str


class UsageOut(BaseModel):
    input_tokens: int
    output_tokens: int


class AssistantOut(BaseModel):
    answer: str
    complete: bool
    stopped: Literal["answered", "step_limit"]
    tool_calls: list[ToolCallOut]
    usage: UsageOut
    model: str
    notice: str = NOTICE
