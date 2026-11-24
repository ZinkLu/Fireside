"""Typed JSON serialization for persistence."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any, cast

from pydantic import TypeAdapter


@lru_cache(maxsize=512)
def _adapter(tp: object) -> TypeAdapter[Any]:
    """Reuse the Pydantic adapter for each stored type."""
    return TypeAdapter(cast(Any, tp))


def to_jsonable(obj: object, tp: object | None = None) -> object:
    """Serialize a domain value to JSON-compatible data."""
    if obj is None:
        return None
    return _adapter(tp or type(obj)).dump_python(obj, mode="json")


def dumps(obj: object, tp: object | None = None) -> str | None:
    if obj is None:
        return None
    return json.dumps(to_jsonable(obj, tp), ensure_ascii=False, separators=(",", ":"))


def loads[T](tp: type[T], raw: str | bytes | None) -> T | None:
    if raw is None:
        return None
    return _adapter(tp).validate_python(json.loads(raw))


def _default(o: object) -> object:
    try:
        return to_jsonable(o)
    except Exception as exc:  # noqa: BLE001
        raise TypeError(f"not JSON serializable: {type(o)!r}") from exc
