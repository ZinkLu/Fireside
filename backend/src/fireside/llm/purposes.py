"""Model call purposes and default slots."""

from __future__ import annotations

from fireside_models.llm import CHEAP_PURPOSES, ModelSlot, Purpose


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
