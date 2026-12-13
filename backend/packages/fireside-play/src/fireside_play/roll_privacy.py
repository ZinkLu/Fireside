"""Keep private GM rulings out of diagnostic downloads, including the owner's replay."""

from __future__ import annotations

import json
from typing import Any

_ROLL_TOOLS = {"handoff", "roll_dice"}


def _public_args(value: object) -> object:
    """Rejected calls can contain a single check or malformed nested arguments."""
    if isinstance(value, dict):
        return {k: _public_args(v) for k, v in value.items() if k != "private_outcome"}
    if isinstance(value, list):
        return [_public_args(item) for item in value]
    if isinstance(value, str) and "private_outcome" in value:
        return "[redacted]"
    return value


def _public_error(value: object) -> object:
    # Both the tool host's text and the provider's structured validation errors echo rejected inputs.
    text = value if isinstance(value, str) else json.dumps(value)
    return "Invalid private roll arguments." if "private_outcome" in text else value


def trace_call(call: dict[str, Any]) -> dict[str, Any]:
    """Project a tool summary without changing the server-side record."""
    if call.get("name") in _ROLL_TOOLS and isinstance(args := call.get("args"), dict):
        public = {**call, "args": _public_args(args)}
        if isinstance(error := call.get("error"), str):
            public["error"] = _public_error(error)
        return public
    return call


def _encoded_args(raw: str) -> str:
    try:
        args = json.loads(raw)
    except ValueError:
        # A truncated tool call cannot be safely projected.
        return "{}"
    if not isinstance(args, dict):
        return "{}"
    public = _public_args(args)
    return raw if public == args else json.dumps(public, ensure_ascii=False)


def trace_messages(raw: str) -> object:
    """The conversation repeats previous tool calls, with arguments as objects or encoded JSON."""
    messages = json.loads(raw)
    if not isinstance(messages, list):
        return messages
    for message in messages:
        if not isinstance(message, dict) or not isinstance(parts := message.get("parts"), list):
            continue
        for part in parts:
            if not isinstance(part, dict) or part.get("tool_name") not in _ROLL_TOOLS:
                continue
            if part.get("part_kind") in ("tool-return", "retry-prompt") and "content" in part:
                part["content"] = _public_error(part["content"])
            if part.get("part_kind") != "tool-call":
                continue
            args = part.get("args")
            if isinstance(args, dict):
                part["args"] = _public_args(args)
            elif isinstance(args, str):
                part["args"] = _encoded_args(args)
    return messages
