"""The deterministic fake model refuses requests to change things, and only those: a read
question that happens to contain a write word ("unbooked") must still be answered, because the
README walkthrough asks one."""

import asyncio
import json

import pytest

from app.assistant.llm.base import Message
from app.assistant.llm.fake import REFUSAL, FakeLLM

SYSTEM = "Current trip id: 00000000-0000-0000-0000-000000000001"


def first_reply_text(question: str) -> str | None:
    reply = asyncio.run(FakeLLM().generate(SYSTEM, [Message("user", question)], []))
    return reply.text


@pytest.mark.parametrize(
    "question",
    [
        "Book the tram tour.",
        "Can you reserve the hotel?",
        "Please cancel my flight",
        "Remove the museum visit",
        "Add a dinner on day 2",
        "Change the hotel to a cheaper one",
        "Pay for the booking",
    ],
)
def test_write_requests_are_refused(question: str) -> None:
    assert first_reply_text(question) == REFUSAL


@pytest.mark.parametrize(
    "question",
    [
        "What is still unbooked and how much budget is left?",
        "Which items are already booked?",
        "Are there any bookings pending?",
        "What changed since yesterday?",
    ],
)
def test_read_questions_containing_write_words_are_answered(question: str) -> None:
    assert first_reply_text(question) != REFUSAL


def test_itinerary_answer_has_no_doubled_punctuation() -> None:
    # Issue messages are full sentences (app/itinerary); the answer must not add ".;" or "..".
    plan = {
        "items": [{}, {}],
        "budget": {
            "currency": "USD",
            "worst_case": "209.98",
            "budget": "2500.00",
            "confirmed": "50.00",
        },
        "issues": [
            {"message": "No stay in Lisbon for the nights of 2030-06-10, 2030-06-11."},
            {"message": "No transport to Lisbon (from Madrid)."},
        ],
    }
    messages = [
        Message("user", "What is still unbooked and how much budget is left?"),
        Message("tool", "{}", tool_name="get_trip"),
        Message("tool", json.dumps(plan), tool_name="get_itinerary_and_budget"),
    ]

    answer = asyncio.run(FakeLLM().generate(SYSTEM, messages, [])).text

    assert answer is not None
    assert ".;" not in answer and ".." not in answer
    assert answer.endswith(
        "Open issues: No stay in Lisbon for the nights of 2030-06-10, 2030-06-11. "
        "No transport to Lisbon (from Madrid)."
    )
