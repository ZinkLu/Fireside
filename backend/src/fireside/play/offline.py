"""Deterministic table responses for the offline provider."""

import json
from collections.abc import Sequence

from fireside.llm.testing import TestProviderControl
from fireside.models.llm import DecisionRequest, Message, Purpose


def _gm(messages: Sequence[Message], seed: int) -> str:
    try:
        beat = json.loads(messages[-1].content)
    except ValueError:
        beat = None
    if isinstance(beat, dict) and "beat" in beat:
        scene = beat.get("scene") if isinstance(beat.get("scene"), dict) else {}
        seats = [s["name"] for s in scene.get("on_scene", ()) if isinstance(s, dict) and "name" in s]
        if seats:
            return json.dumps({"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": seats}})
    return "The passage opens ahead.\n\nCold air drifts up from below. What do you examine first?"


def _continue_queue(request: DecisionRequest) -> dict[str, object]:
    """The channel judge's offline decision model: the characters are still talking, so the queue goes on."""
    return {
        "model": "default",
        "answers": {
            "floor": {
                "type": "choice",
                "choice": "continue_queue",
                "confidence": 1.0,
                "probabilities": {"gm_intervene": 0.0, "continue_queue": 1.0},
            }
        },
        "usage": {"input_tokens": len(json.dumps(request.state, ensure_ascii=False)) // 4, "output_tokens": 0},
    }


def _llm_continue_queue(messages: Sequence[Message], seed: int) -> str:
    """The channel judge's offline language model, when it judges in a decision model's place: the queue goes on.

    It answers with its choice and a reason only, leaving the self-assessed scores out.
    """
    answer = {"choice": "continue_queue", "probabilities": None, "confidence": None, "reason": "They are talking."}
    return json.dumps({"floor": answer})


#: An unseated figure's line, as a voice fork of the GM's session answers in the seat reply's tags.
VOICE_REPLY = "<action>Looks up from the shadows.</action>\n<speech>You are not the first to come this way.</speech>"


def install() -> None:
    replies = {
        Purpose.gm_prep: (
            "## Persistent Module Guardrails & Core Clocks\nKeep to what the module establishes.\n\n"
            "## Now\nOpen in the first scene.\n\n## Cast and knowledge\nCall on the present characters.\n\n"
            "## Branches and foreshadowing\nIntroduce the first obstacle.\n\n## Cues\nOffer the cast a choice."
        ),
        Purpose.seat_turn: (
            "<action>Raises the lantern toward the passage.</action>\n"
            "<speech>I examine the passage before moving forward.</speech>"
        ),
        Purpose.gm_voice: VOICE_REPLY,
    }
    for purpose, reply in replies.items():
        TestProviderControl.register_responder(purpose, lambda messages, seed, text=reply: text)
    TestProviderControl.register_responder(Purpose.gm_turn, _gm)
    TestProviderControl.register_decision_responder(Purpose.channel_judge.value, _continue_queue)
    TestProviderControl.register_responder(Purpose.channel_judge, _llm_continue_queue)
