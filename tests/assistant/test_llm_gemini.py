"""The Gemini adapter's pure parts: schema conversion and message mapping (no network)."""

from app.assistant.llm.base import Message, ToolCall
from app.assistant.llm.gemini import to_contents, to_gemini_schema


def test_schema_keeps_only_what_gemini_accepts() -> None:
    schema = {
        "type": "object",
        "title": "search_optionsArguments",
        "additionalProperties": False,
        "$schema": "http://json-schema.org/draft-07/schema#",
        "properties": {
            "trip_id": {"type": "string", "title": "Trip Id", "description": "The trip."},
            "category": {"enum": ["transport", "activity"], "type": "string"},
            "destination": {"type": "integer", "minimum": 0, "description": "Position."},
        },
        "required": ["trip_id", "category", "destination"],
    }

    assert to_gemini_schema(schema) == {
        "type": "object",
        "properties": {
            "trip_id": {"type": "string", "description": "The trip."},
            "category": {"type": "string", "enum": ["transport", "activity"]},
            "destination": {"type": "integer", "minimum": 0, "description": "Position."},
        },
        "required": ["trip_id", "category", "destination"],
    }


def test_messages_map_to_gemini_roles_and_function_parts() -> None:
    messages = [
        Message("user", "Find a hotel"),
        Message("assistant", "", (ToolCall("c1", "get_trip", {"trip_id": "t"}),)),
        Message("tool", '{"name":"Lisbon"}', tool_call_id="c1", tool_name="get_trip"),
        Message("tool", "Trip not found.", tool_call_id="c2", tool_name="get_trip", is_error=True),
    ]

    contents = to_contents(messages)

    assert [c.role for c in contents] == ["user", "model", "user", "user"]
    assert contents[1].parts[0].function_call.name == "get_trip"
    assert contents[1].parts[0].function_call.args == {"trip_id": "t"}
    assert contents[2].parts[0].function_response.response == {"result": '{"name":"Lisbon"}'}
    assert contents[3].parts[0].function_response.response == {"error": "Trip not found."}
