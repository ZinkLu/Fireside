"""Deterministic table responses for the offline provider."""

import json
from collections.abc import Sequence

from fireside.llm.testing import TestProviderControl
from fireside.models.llm import Message, Purpose


def _gm(messages: Sequence[Message], seed: int) -> str:
    try:
        beat = json.loads(messages[-1].content)
    except ValueError:
        beat = None
    if isinstance(beat, dict) and "beat" in beat and not beat.get("pending_speakers"):
        seats = [s["name"] for s in beat["seats"] if s["role"] != "gm" and s["group"] == beat["group"]]
        if seats:
            return json.dumps({"tool_name": "call_on", "arguments": {"seats": seats}})
    return "The passage opens ahead. What do you examine first?"


def install() -> None:
    replies = {
        Purpose.gm_prep: "Start with the opening scene. Introduce its first obstacle and offer the cast a choice.",
        Purpose.seat_turn: "I examine the passage before moving forward.",
    }
    for purpose, reply in replies.items():
        TestProviderControl.register_responder(purpose, lambda messages, seed, text=reply: text)
    TestProviderControl.register_responder(Purpose.gm_turn, _gm)
