"""Grounding check for assistant answers: every offer id and every money amount the answer
states must appear in a tool result of the same run. Pure functions, no IO."""

import re
from decimal import Decimal, InvalidOperation

OFFER_ID = re.compile(r"\b(?:act|htl|flt|trn)-[a-z]{3}-[a-z0-9-]*[a-z0-9]\b")
# Money as an answer may write it: $1,234.50 / 1234.50 USD / USD 1234.5 / 1,234 dollars
MONEY = re.compile(
    r"(?:\$|USD\s?)(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s?(?:USD|dollars?)\b", re.IGNORECASE
)
# In tool results (JSON) amounts are 2-decimal strings; any number counts as available.
NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _decimal(text: str) -> Decimal | None:
    try:
        return Decimal(text.replace(",", ""))
    except InvalidOperation:
        return None


def offer_ids(text: str) -> set[str]:
    return set(OFFER_ID.findall(text))


def amounts(answer: str) -> set[Decimal]:
    found = set()
    for match in MONEY.finditer(answer):
        value = _decimal(match.group(1) or match.group(2))
        if value is not None:
            found.add(value)
    return found


def numbers(tool_text: str) -> set[Decimal]:
    return {d for d in (_decimal(n) for n in NUMBER.findall(tool_text)) if d is not None}


def ungrounded(answer: str, tool_texts: list[str]) -> list[str]:
    """What the answer states that no tool result supports (empty when grounded)."""
    evidence = "\n".join(tool_texts)
    known_ids, known_numbers = offer_ids(evidence), numbers(evidence)
    problems = [
        f"offer id {i} not in any tool result" for i in sorted(offer_ids(answer) - known_ids)
    ]
    problems += [
        f"amount {a} not in any tool result"
        for a in sorted(amounts(answer))
        if a not in known_numbers
    ]
    return problems
