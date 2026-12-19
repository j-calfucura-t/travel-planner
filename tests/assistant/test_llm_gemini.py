"""The Gemini adapter's pure parts: schema conversion and message mapping (no network)."""

from google.genai import types

from app.assistant.llm.base import Message, ToolCall
from app.assistant.llm.gemini import reply_from, to_contents, to_gemini_schema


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


def test_thought_signature_on_a_function_call_is_kept_and_sent_back() -> None:
    # Gemini 3 models reject the next turn with HTTP 400 unless each function call part
    # comes back with the thought_signature it was given.
    response = types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(
                    role="model",
                    parts=[
                        types.Part(
                            function_call=types.FunctionCall(
                                id="c1", name="get_trip", args={"trip_id": "t"}
                            ),
                            thought_signature=b"opaque-signature",
                        ),
                        types.Part(
                            function_call=types.FunctionCall(
                                id="c2", name="get_itinerary_and_budget", args={"trip_id": "t"}
                            )
                        ),
                    ],
                )
            )
        ],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=11, candidates_token_count=3
        ),
    )

    reply = reply_from(response)

    assert [c.signature for c in reply.tool_calls] == [b"opaque-signature", None]
    assert (reply.usage.input_tokens, reply.usage.output_tokens) == (11, 3)

    contents = to_contents([Message("assistant", "", reply.tool_calls)])

    assert [p.thought_signature for p in contents[0].parts] == [b"opaque-signature", None]
    assert contents[0].parts[0].function_call.name == "get_trip"
