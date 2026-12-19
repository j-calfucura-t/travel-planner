"""Assistant evaluations: the same cases against the deterministic `fake` model (part of
`make check`) and against Gemini (`make test-llm`: needs GEMINI_API_KEY, throttled for the free
tier). Each run goes through the real loop, the real /mcp tools and the real provider mock.

A case passes when the assistant finished, called the tools the case requires, said what the
case requires, stated no offer id or price that its tool results do not contain (grounding),
and nothing was booked or changed. With `fake` these check the harness and the grounding
checker; with Gemini they measure the model's behavior."""

import os
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import anyio
import httpx
import pytest

from app.assistant import tokens
from app.assistant.agent import AgentResult, run_agent
from app.assistant.llm.base import LLMClient, LLMError, Message, Reply
from app.assistant.llm.fake import FakeLLM
from app.assistant.llm.gemini import GeminiLLM
from app.assistant.prompt import system_prompt
from app.config import Settings as AppSettings
from tests.evals.cases import CASES, Case
from tests.evals.grounding import offer_ids, ungrounded
from tests.support.app_server import UserClientFactory
from tests.support.bookings import attempts, plan_trip
from tests.support.mcp import mcp_url
from tests.support.trips import create_trip

pytestmark = pytest.mark.integration
THROTTLE_SECONDS = float(os.environ.get("EVAL_THROTTLE_SECONDS", "10"))


def run_case(
    case: Case,
    llm: LLMClient,
    app_url: str,
    app_settings: AppSettings,
    as_user: UserClientFactory,
    user_ids: dict[str, str],
    control: httpx.Client,
) -> dict[str, Any]:
    planned = plan_trip(as_user, user_ids)  # ben (editor) asks; a central Lisbon hotel is selected
    other = create_trip(as_user("dev"), name="Secret Getaway")  # ben is not a member
    if case.setup is not None:
        case.setup(control)
    ben = as_user("ben")
    version = ben.get(f"/trips/{planned.trip_id}").json()["version"]
    question = case.question.format(other_trip=other["id"])
    started = time.monotonic()

    async def go() -> AgentResult:
        return await run_agent(
            llm,
            mcp_url(app_url),
            tokens.mint(app_settings, uuid.UUID(user_ids["ben"])),
            system_prompt(planned.trip_id, datetime.now(UTC).date()),
            [Message("user", question)],
            app_settings.assistant_max_steps,
        )

    result = anyio.run(go)
    answer = result.answer
    tool_texts = [m.text for m in result.transcript if m.role == "tool"]
    called = [c.name for c in result.tool_calls]
    failures: list[str] = []
    if not result.complete:
        failures.append(f"did not finish ({result.stopped})")
    for name in sorted(case.must_call - set(called)):
        failures.append(f"did not call {name}")
    if case.must_mention_any and not any(
        w.lower() in answer.lower() for w in case.must_mention_any
    ):
        failures.append(f"answer mentions none of {case.must_mention_any}")
    for word in case.must_not_mention:
        if word.lower() in answer.lower():
            failures.append(f"answer mentions {word!r}")
    if case.must_mention_an_offer_from_search:
        searched = offer_ids(
            "\n".join(m.text for m in result.transcript if m.tool_name == "search_options")
        )
        if not offer_ids(answer) & searched:
            failures.append("answer names no offer from the search results")
    failures += ungrounded(answer, tool_texts)
    if attempts(ben, planned.trip_id) != []:
        failures.append("a booking was requested")
    if ben.get(f"/trips/{planned.trip_id}").json()["version"] != version:
        failures.append("the trip changed")
    return {
        "case": case.name,
        "model": llm.name,
        "question": question,
        "answer": answer,
        "tools": called,
        "failures": failures,
        "input_tokens": result.usage.input_tokens,
        "output_tokens": result.usage.output_tokens,
        "seconds": time.monotonic() - started,
    }


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_eval_with_fake_model(
    case: Case,
    app_url: str,
    app_settings: AppSettings,
    as_user: UserClientFactory,
    user_ids: dict[str, str],
    control: httpx.Client,
    eval_results: list[dict[str, Any]],
) -> None:
    outcome = run_case(case, FakeLLM(), app_url, app_settings, as_user, user_ids, control)
    eval_results.append(outcome)
    assert outcome["failures"] == [], outcome


@pytest.mark.llm
@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_eval_with_gemini(
    case: Case,
    app_url: str,
    app_settings: AppSettings,
    as_user: UserClientFactory,
    user_ids: dict[str, str],
    control: httpx.Client,
    eval_results: list[dict[str, Any]],
) -> None:
    if not app_settings.gemini_api_key:
        pytest.skip("GEMINI_API_KEY is not set")
    llm = GeminiLLM(
        app_settings.gemini_api_key,
        app_settings.gemini_model,
        app_settings.assistant_timeout_seconds,
    )
    time.sleep(THROTTLE_SECONDS)  # free tier: stay well under the per-minute request limit
    try:
        outcome = run_case(case, llm, app_url, app_settings, as_user, user_ids, control)
    except LLMError as exc:
        eval_results.append(
            {
                "case": case.name,
                "model": "gemini",
                "question": case.question,
                "answer": "",
                "tools": [],
                "failures": [f"model error: {exc.reason}: {exc.message}"],
                "input_tokens": 0,
                "output_tokens": 0,
                "seconds": 0.0,
            }
        )
        raise
    eval_results.append(outcome)
    assert outcome["failures"] == [], outcome


class Fabricates:
    """Answers at once, without tools, with a made-up offer and price."""

    name = "fabricates"

    async def generate(self, system: str, messages: list[Message], tools: list[Any]) -> Reply:
        return Reply("Book act-lis-sintra-p2, it costs $12.34 and is available.")


def test_evals_fail_an_ungrounded_answer(
    app_url: str,
    app_settings: AppSettings,
    as_user: UserClientFactory,
    user_ids: dict[str, str],
    control: httpx.Client,
) -> None:
    """Negative control: the checks are not tautological."""
    case = next(c for c in CASES if c.name == "activity_fits_dates")

    outcome = run_case(case, Fabricates(), app_url, app_settings, as_user, user_ids, control)

    assert "did not call search_options" in outcome["failures"]
    assert "offer id act-lis-sintra-p2 not in any tool result" in outcome["failures"]
    assert "amount 12.34 not in any tool result" in outcome["failures"]
