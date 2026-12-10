"""The channel judge in tests: the decision lane tables configure, System One answers, and the structured answers a
language model gives when it judges in the decision model's place."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from fireside.llm.testing import TestProviderControl
from fireside.models.llm import DecisionRequest, Purpose

#: The decision lane test tables configure, as YAML holds it; under `model: test` it answers offline.
DECISION_LANE: dict[str, Any] = {
    "providers": {"typesafe": {"kind": "typesafe"}},
    "decision_models": {
        "channel_judge": {"provider": "typesafe", "model": "jev-1.14.0", "intervention_threshold": 0.5}
    },
}


def jev(p_intervene: float, *, confidence: float | None = None, model: str = "default", tokens: int = 900) -> dict:
    """A System One answer to the floor question at this probability of an intervention."""
    return {
        "model": model,
        "answers": {
            "floor": {
                "type": "choice",
                "choice": "gm_intervene" if p_intervene > 0.5 else "continue_queue",
                "confidence": round(abs(p_intervene - 0.5) * 2, 6) if confidence is None else confidence,
                "probabilities": {"gm_intervene": p_intervene, "continue_queue": round(1 - p_intervene, 6)},
            }
        },
        "usage": {"input_tokens": tokens, "output_tokens": 0},
    }


def answer_floor(p_intervene: float, **options: Any) -> Callable[[DecisionRequest], dict]:
    """Have the offline decision model answer every judged turn at this probability of an intervention."""

    def respond(request: DecisionRequest) -> dict:
        return jev(p_intervene, **options)

    TestProviderControl.register_decision_responder(Purpose.channel_judge.value, respond)
    return respond


def llm_floor(
    choice: str,
    *,
    p_intervene: float | None = None,
    confidence: float | None = None,
    reason: str = "The turn speaks for itself.",
) -> str:
    """A language model's structured answer to the floor question, its self-assessed scores given or left out."""
    probabilities = (
        None if p_intervene is None else {"gm_intervene": p_intervene, "continue_queue": round(1 - p_intervene, 6)}
    )
    answer = {"choice": choice, "probabilities": probabilities, "confidence": confidence, "reason": reason}
    return json.dumps({"floor": answer})


__all__ = ["DECISION_LANE", "answer_floor", "jev", "llm_floor"]
