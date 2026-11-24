"""Model call purposes and default slots."""

from __future__ import annotations

from enum import StrEnum
from typing import Final


class Purpose(StrEnum):
    authoring_chat = "authoring_chat"
    authoring_generate = "authoring_generate"
    rule_sandbox = "rule_sandbox"
    wiki_rewrite = "wiki_rewrite"
    summary_draft = "summary_draft"  # Draft a document summary from the body.
    gm_turn = "gm_turn"  # One AI GM turn.
    gm_prep = "gm_prep"  # Pregame preparation may fail independently of game creation.
    seat_turn = "seat_turn"  # One AI player or NPC turn.


class Tier(StrEnum):
    """Catalog tier used for automatic model selection."""

    strong = "strong"
    standard = "standard"
    cheap = "cheap"
    local = "local"


class ModelSlot(StrEnum):
    """Default model slot for a call without an explicit selection."""

    default = "default"
    cheap = "cheap"


#: Lightweight tasks use the cheap model unless the agent specifies a model.
CHEAP_PURPOSES: Final[frozenset[Purpose]] = frozenset({Purpose.summary_draft})


def slot_for(purpose: Purpose) -> ModelSlot:
    return ModelSlot.cheap if purpose in CHEAP_PURPOSES else ModelSlot.default


def as_purpose(value: Purpose | str) -> Purpose:
    """Validate and normalize a purpose."""
    if isinstance(value, Purpose):
        return value
    try:
        return Purpose(value)
    except ValueError as exc:
        from fireside_kernel.errors import ValidationError

        raise ValidationError(f"Unknown purpose: {value}", {"reason": "unknown_purpose", "purpose": value}) from exc
