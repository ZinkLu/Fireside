"""The storage codec changes neither instructions nor any other model-message content."""

import json

import pytest
from pydantic_ai.messages import (
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

from fireside.store.session_messages import decode_messages, encode_messages


def test_instruction_references_preserve_exact_native_message_bytes():
    first = 'Frozen instructions.\n\nUnicode: café 🌲; quotes: "\\"; trailing spaces:  '
    second = first + "\nChanged for a later request."
    messages = [
        ModelRequest([UserPromptPart("Begin.")], instructions=first),
        ModelResponse(
            [
                ThinkingPart("Private thought.", signature="encrypted", provider_name="test"),
                ToolCallPart("read", {"n": 1}, "call1"),
            ],
            provider_name="test",
            provider_response_id="response1",
            provider_details={"opaque": {"value": [None, True, 1e-7]}},
        ),
        ModelRequest([ToolReturnPart("read", {"text": first}, "call1")], instructions=first),
        ModelResponse([TextPart("Done.")]),
        ModelRequest([UserPromptPart("Continue.")], instructions=second),
        ModelRequest([UserPromptPart("Without instructions.")], instructions=None),
        ModelRequest([UserPromptPart("Explicitly empty.")], instructions=""),
    ]
    original = ModelMessagesTypeAdapter.dump_json(messages)
    stored, instructions = encode_messages(original.decode())
    assert list(instructions.values()) == [first, second, ""]
    assert stored[0].instructions_key == stored[2].instructions_key
    restored = decode_messages(stored, instructions)
    assert ModelMessagesTypeAdapter.dump_json(ModelMessagesTypeAdapter.validate_json(restored)) == original
    assert json.loads(restored) == json.loads(original)


def test_missing_null_and_empty_instructions_and_opaque_messages_remain_distinct():
    messages = [
        {"kind": "request", "parts": []},
        {"kind": "request", "instructions": None, "parts": []},
        {"kind": "request", "instructions": "", "parts": []},
        {"kind": "response", "instructions": "leave this untouched", "opaque": [1, False, None]},
        "a different loop's message",
        None,
    ]
    stored, instructions = encode_messages(json.dumps(messages))
    assert json.loads(decode_messages(stored, instructions)) == messages
    assert list(instructions.values()) == [""]


def test_a_session_must_still_be_a_message_list():
    with pytest.raises(ValueError, match="list of messages"):
        encode_messages('{"messages": []}')
