"""The channel judge's decision model in tests: the lane tables configure and System One answers to give it."""

from __future__ import annotations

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


__all__ = ["DECISION_LANE", "answer_floor", "jev"]
