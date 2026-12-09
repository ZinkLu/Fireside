"Project the visible text of an unfinished authoring response."

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, TypeAdapter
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


__all__ = ["parse_partial"]
