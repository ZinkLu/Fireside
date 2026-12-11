"""The stored conversation format: ordered messages with shared request instructions.

The repository exposes the loop's ordinary JSON message list. Only the storage representation replaces a
request's instruction string with a reference; absent/null instructions and every other field stay as written.
Different instruction strings have different references, including across model changes and compaction.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from typing import NamedTuple

from pydantic import JsonValue


class StoredMessage(NamedTuple):
    message_json: str
    instructions_key: str | None


def encode_messages(messages_json: str) -> tuple[list[StoredMessage], dict[str, str]]:
    """Split a loop's message list, retaining one copy of each exact instruction string."""
    messages: JsonValue = json.loads(messages_json)
    if not isinstance(messages, list):
        raise ValueError("An agent session is a list of messages.")
    stored: list[StoredMessage] = []
    instructions: dict[str, str] = {}
    for message in messages:
        key = None
        if isinstance(message, dict) and message.get("kind") == "request":
            content = message.get("instructions")
            if isinstance(content, str):
                key = hashlib.sha256(content.encode()).hexdigest()
                instructions[key] = content
                # Retain the field's position as well as the difference between missing, null and empty instructions.
                message["instructions"] = None
        stored.append(StoredMessage(json.dumps(message, ensure_ascii=False, separators=(",", ":")), key))
    return stored, instructions


def decode_messages(messages: Iterable[StoredMessage], instructions: Mapping[str, str]) -> str:
    """Restore every request's own instructions before the loop or compaction sees the history."""
    restored: list[JsonValue] = []
    for stored in messages:
        message: JsonValue = json.loads(stored.message_json)
        if stored.instructions_key is not None:
            if not isinstance(message, dict):
                raise ValueError("Only a request can reference instructions.")
            message["instructions"] = instructions[stored.instructions_key]
        restored.append(message)
    return json.dumps(restored, ensure_ascii=False, separators=(",", ":"))
