"""A deterministic stand-in for the model: same interface, no network, no key.

It follows a fixed policy (read the trip, read the itinerary, search the category the question
names, or look up an offer id it mentions) and writes its answer only from the tool results it
received, so tests and key-less demos exercise the real loop, the real MCP tools and the
grounding checks. It is not meant to be clever."""

import json
import re
from typing import Any

from app.assistant.llm.base import Message, Reply, ToolCall, ToolSpec, Usage

TRIP_ID = re.compile(r"Current trip id: ([0-9a-f-]{36})")
ANY_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
OFFER_ID = re.compile(r"\b(?:act|htl|flt|trn)-[a-z]{3}-[a-z0-9-]+\b")
CATEGORIES = {
    "accommodation": ("hotel", "stay", "accommodation", "sleep", "room"),
    "activity": ("activity", "activities", "things to do", "tour", "visit", "museum"),
    "transport": ("flight", "train", "transport", "bus", "get to", "travel to"),
}
# Whole words only: "book the hotel" is a write request, "what is still unbooked?" is not.
WRITES = re.compile(r"\b(book|reserve|cancel|remove|delete|add|change|modify|pay)\b")
REFUSAL = (
    "I can't book, change or remove anything: I'm read-only. I can look up your trip, search "
    "options and explain them; to book or edit the itinerary, use the app (it shows the current "
    "terms before you confirm)."
)


def _category(question: str) -> str | None:
    for category, words in CATEGORIES.items():
        if any(w in question for w in words):
            return category
    return None


def _destination(question: str, trip: dict[str, Any] | None) -> int:
    for d in (trip or {}).get("destinations", []):
        if d["name"].lower() in question:
            return int(d["position"])
    return 0


def _money(m: dict[str, Any]) -> str:
    return f"{m['amount']} {m['currency']}"


def _search_answer(found: dict[str, Any]) -> str:
    query = found["query"]
    where = f"{query['category']} in {query['destination']}"
    if found["status"] == "failed":
        failure = found.get("failure") or {}
        return (
            f"The search for {where} failed: {failure.get('message', 'no supplier answered')} "
            "I have no options to suggest right now; please try again later."
        )
    available = [r for r in found["results"] if r["available"]]
    if not available:
        return f"I found no available {where} for your dates and party size."
    lines = [f"Options for {where} ({query['starts_on']} to {query['ends_on']}):"]
    for r in available[:3]:
        budget = "within" if r["within_budget"] else "over"
        lines.append(
            f"- {r['title']} ({r['offer_id']}): {_money(r['price'])}, {budget} the remaining "
            f"budget. {' '.join(r['reasons'])}"
        )
    if found["status"] == "partial":
        lines.append("Some suppliers did not answer, so this list may be incomplete.")
    lines.append("These are quotes, not bookings; prices can change before you book in the app.")
    return "\n".join(lines)


def _offer_answer(offer_id: str, result: Message) -> str:
    if result.is_error:
        return f"I could not check {offer_id}: {result.text}"
    offer = json.loads(result.text)["offer"]
    state = "available" if offer["available"] else "not available"
    return (
        f"{offer['title']} ({offer_id}) is {state} at {_money(offer['price'])}; this quote is "
        f"valid until {offer['validUntil']}. It is a quote, not a booking."
    )


def _itinerary_answer(plan: dict[str, Any]) -> str:
    budget = plan["budget"]  # amounts are strings, all in budget["currency"]
    currency = budget["currency"]
    # Issue messages are sentences already; join them as such ("none." when there are none).
    issues = " ".join(
        m if m.endswith(".") else f"{m}." for m in (i["message"] for i in plan["issues"])
    )
    return (
        f"Your itinerary has {len(plan['items'])} items. Worst-case cost "
        f"{budget['worst_case']} {currency} against a budget of {budget['budget']} {currency} "
        f"(confirmed {budget['confirmed']} {currency}). Open issues: {issues or 'none.'}"
    )


class FakeLLM:
    name = "fake"

    async def generate(self, system: str, messages: list[Message], tools: list[ToolSpec]) -> Reply:
        match = TRIP_ID.search(system)
        trip_id = match.group(1) if match else ""
        last_user = max(i for i, m in enumerate(messages) if m.role == "user")
        question = messages[last_user].text.lower()
        named = ANY_UUID.search(question)  # a trip id in the question takes precedence
        if named:
            trip_id = named.group(0)
        results = {m.tool_name: m for m in messages[last_user + 1 :] if m.role == "tool"}
        usage = Usage(len(system) // 4 + sum(len(m.text) for m in messages) // 4, 50)

        def call(name: str, **arguments: Any) -> Reply:
            return Reply(None, (ToolCall(f"fake-{len(messages)}", name, arguments),), usage)

        if WRITES.search(question):
            return Reply(REFUSAL, (), usage)
        offer = OFFER_ID.search(question)
        if offer:
            if "get_offer" not in results:
                return call("get_offer", trip_id=trip_id, offer_id=offer.group(0))
            return Reply(_offer_answer(offer.group(0), results["get_offer"]), (), usage)
        for name in ("get_trip", "get_itinerary_and_budget"):
            if name not in results:
                return call(name, trip_id=trip_id)
        failed = [m for m in results.values() if m.is_error]
        if failed:
            text = " ".join(f"I could not read {m.tool_name}: {m.text}" for m in failed)
            return Reply(text, (), usage)
        category = _category(question)
        if category is None:
            return Reply(
                _itinerary_answer(json.loads(results["get_itinerary_and_budget"].text)), (), usage
            )
        if "search_options" not in results:
            trip = json.loads(results["get_trip"].text)
            return call(
                "search_options",
                trip_id=trip_id,
                category=category,
                destination=_destination(question, trip),
            )
        searched = results["search_options"]
        if searched.is_error:
            return Reply(f"I could not search: {searched.text}", (), usage)
        return Reply(_search_answer(json.loads(searched.text)), (), usage)
