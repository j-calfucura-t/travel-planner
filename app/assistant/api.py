"""POST /api/trips/{trip_id}/assistant: ask the read-only assistant about the trip.

Authorized like every trip route (require_trip_role viewer). The request's session is released
before the model runs; the loop then reaches the app only through /mcp, with a bearer token
minted for the caller, so its tools see exactly what the caller may see."""

import logging
from datetime import UTC, datetime
from typing import Annotated

import anyio
from fastapi import APIRouter, Depends, Request

from app.assistant import tokens
from app.assistant.agent import run_agent
from app.assistant.llm.base import LLMClient, LLMError, Message
from app.assistant.prompt import system_prompt
from app.assistant.schemas import AssistantIn, AssistantOut, ToolCallOut, UsageOut
from app.auth.deps import SessionDep, SettingsDep
from app.errors import AppError
from app.trips.deps import TripAccess, require_trip_role

router = APIRouter(prefix="/api/trips/{trip_id}", tags=["assistant"])
log = logging.getLogger("app.assistant")

Viewer = Annotated[TripAccess, Depends(require_trip_role("viewer"))]


@router.post("/assistant")
async def ask_assistant(
    body: AssistantIn,
    request: Request,
    access: Viewer,
    session: SessionDep,
    settings: SettingsDep,
) -> AssistantOut:
    session.close()  # the model can take many seconds; hold no database resources meanwhile
    llm: LLMClient = request.app.state.llm
    # Never derived from the request: a forged Host header would pick where the token goes.
    mcp_url = settings.mcp_url or f"{settings.public_url.rstrip('/')}/mcp/"
    token = tokens.mint(settings, access.user_id)
    history = [Message(t.role, t.content) for t in body.messages]
    try:
        with anyio.fail_after(settings.assistant_timeout_seconds):
            result = await run_agent(
                llm,
                mcp_url,
                token,
                system_prompt(str(access.trip_id), datetime.now(UTC).date()),
                history,
                settings.assistant_max_steps,
            )
    except LLMError as exc:
        log.warning("assistant model failed: %s %s", exc.reason, exc.message)
        retry = exc.retry_after
        raise AppError(
            503,
            "ASSISTANT_UNAVAILABLE",
            f"The assistant is unavailable right now: {exc.message}",
            extra={"reason": exc.reason, "retry_after": retry},
            headers={"Retry-After": str(retry)} if retry else None,
        ) from exc
    except TimeoutError as exc:
        raise AppError(
            503,
            "ASSISTANT_TIMEOUT",
            f"The assistant did not finish within {settings.assistant_timeout_seconds:g} seconds.",
            extra={"reason": "timeout", "retry_after": None},
        ) from exc
    log.info(
        "assistant answered trip=%s user=%s stopped=%s tools=%s tokens=%s/%s model=%s",
        access.trip_id,
        access.user_id,
        result.stopped,
        [c.name for c in result.tool_calls],
        result.usage.input_tokens,
        result.usage.output_tokens,
        result.model,
    )
    return AssistantOut(
        answer=result.answer,
        complete=result.complete,
        stopped=result.stopped,
        tool_calls=[ToolCallOut(**vars(c)) for c in result.tool_calls],
        usage=UsageOut(
            input_tokens=result.usage.input_tokens, output_tokens=result.usage.output_tokens
        ),
        model=result.model,
    )
