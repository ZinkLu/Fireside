"""Deterministic table responses for the offline provider.

Like a real model's, each offline reply carries a working note outside its tags, which the table never shows: only
the content of the Narrator's narration blocks and a character's speech and action blocks is public.
"""

import json
from collections.abc import Sequence

from fireside_llm.testing import TestProviderControl
from fireside_models.llm import DecisionRequest, Message, Purpose

#: The offline Narrator's beat: a private note, then its narration in the tag the table publishes.
NARRATOR_NARRATION = (
    "Checking who holds the floor before I narrate.\n"
    "<narration>The passage opens ahead.\n\nCold air drifts up from below. What do you examine first?</narration>"
)
#: An unseated figure's line, as a voice fork of the Narrator's session answers in a character's tags.
VOICE_REPLY = (
    "The figure only knows the path.\n"
    "<action>Looks up from the shadows.</action>\n<speech>You are not the first to come this way.</speech>"
)


def _narrator(messages: Sequence[Message], seed: int) -> str:
    try:
        # A beat's prompt comes first; the host's notebook, when it holds text, follows it as my_note.
        beat, _ = json.JSONDecoder().raw_decode(messages[-1].content)
    except ValueError:
        beat = None
    if isinstance(beat, dict) and "beat" in beat:
        scene = beat.get("scene") if isinstance(beat.get("scene"), dict) else {}
        seats = [s["name"] for s in scene.get("on_scene", ()) if isinstance(s, dict) and "name" in s]
        if seats:
            return json.dumps({"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": seats}})
    return NARRATOR_NARRATION


def _continue_queue(request: DecisionRequest) -> dict[str, object]:
    """The Judge's offline decision model: the characters are still talking, so the queue goes on."""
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
    """The Judge's offline language model, when it judges in a decision model's place: the queue goes on.

    It answers with its choice and a reason only, leaving the self-assessed scores out.
    """
    answer = {"choice": "continue_queue", "probabilities": None, "confidence": None, "reason": "They are talking."}
    return json.dumps({"floor": answer})


def install() -> None:
    replies = {
        Purpose.gm_prep: (
            "## Persistent Module Guardrails & Core Clocks\nKeep to what the module establishes.\n\n"
            "## Now\nOpen in the first scene.\n\n## Cast and knowledge\nCall on the present characters.\n\n"
            "## Branches and foreshadowing\nIntroduce the first obstacle.\n\n## Cues\nOffer the cast a choice."
        ),
        Purpose.seat_turn: (
            "Look before moving on.\n"
            "<action>Raises the lantern toward the passage.</action>\n"
            "<speech>I examine the passage before moving forward.</speech>"
        ),
        Purpose.gm_voice: VOICE_REPLY,
    }
    for purpose, reply in replies.items():
        TestProviderControl.register_responder(purpose, lambda messages, seed, text=reply: text)
    TestProviderControl.register_responder(Purpose.gm_turn, _narrator)
    TestProviderControl.register_decision_responder(Purpose.channel_judge.value, _continue_queue)
    TestProviderControl.register_responder(Purpose.channel_judge, _llm_continue_queue)
