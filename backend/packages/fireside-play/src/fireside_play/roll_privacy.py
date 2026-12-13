"""Keep private GM rulings out of diagnostic downloads, including the owner's replay."""

from __future__ import annotations

import json
from typing import Any

_ROLL_TOOLS = {"handoff", "roll_dice"}


def _public_args(args: dict[str, Any]) -> dict[str, Any]:
    public = {k: v for k, v in args.items() if k != "private_outcome"}
    if isinstance(rolls := args.get("rolls"), list):
        public["rolls"] = [_public_args(r) if isinstance(r, dict) else r for r in rolls]
    return public


def trace_call(call: dict[str, Any]) -> dict[str, Any]:
    """Project a tool summary without changing the server-side record."""
    if call.get("name") in _ROLL_TOOLS and isinstance(args := call.get("args"), dict):
        return {**call, "args": _public_args(args)}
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
            if not isinstance(part, dict) or part.get("part_kind") != "tool-call":
                continue
            if part.get("tool_name") not in _ROLL_TOOLS:
                continue
            args = part.get("args")
            if isinstance(args, dict):
                part["args"] = _public_args(args)
            elif isinstance(args, str):
                part["args"] = _encoded_args(args)
    return messages
