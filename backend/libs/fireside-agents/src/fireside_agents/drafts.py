"Project the visible text of an unfinished authoring response."

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Any

from pydantic import BaseModel, TypeAdapter, create_model
from pydantic import ValidationError as PydanticValidationError

# Withhold an incomplete escape at the end of a partial JSON string.
_DANGLING_ESCAPE = re.compile(r"(?<!\\)(?:\\\\)*\\(?:u[0-9a-fA-F]{0,3})?$")
_PARTIAL_ADAPTERS: dict[type[BaseModel], TypeAdapter[Any]] = {}


def parse_partial[M: BaseModel](text: str, model: type[M]) -> M | None:
    "Decode the available fields in cumulative structured output."
    if text.lstrip().startswith("```"):
        text = text[text.find("{") :]
    match = _DANGLING_ESCAPE.search(text)
    if match is not None:
        text = text[: text.rfind("\\")]
    adapter = _PARTIAL_ADAPTERS.get(model)
    if adapter is None:
        adapter = _PARTIAL_ADAPTERS[model] = TypeAdapter(model)
    try:
        parsed = adapter.validate_json(text, experimental_allow_partial="trailing-strings")
    except PydanticValidationError:
        return None
    return parsed if isinstance(parsed, model) else None


def field_projector(fields: Sequence[str], on_update: Callable[[str, str], None]) -> Callable[[str], None]:
    "Notify the observer when a selected string field changes."
    spec: dict[str, Any] = dict.fromkeys(fields, (str | None, None))
    partial = create_model("PartialOutput", **spec)
    last: dict[str, str] = {}

    def project(raw: str) -> None:
        parsed = parse_partial(raw, partial)
        if parsed is None:
            return
        for name in fields:
            text = getattr(parsed, name)
            if text and text != last.get(name):
                last[name] = text
                on_update(name, text)

    return project


__all__ = ["field_projector", "parse_partial"]
