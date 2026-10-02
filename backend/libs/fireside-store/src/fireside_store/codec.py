"""dataclass ↔ JSON 编解码（pydantic TypeAdapter；领域实体是 frozen dataclass）。"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any, TypeVar

from pydantic import TypeAdapter

T = TypeVar("T")


@lru_cache(maxsize=512)
def _adapter(tp: Any) -> TypeAdapter[Any]:
    return TypeAdapter(tp)


def to_jsonable(obj: Any, tp: Any | None = None) -> Any:
    """转为可 JSON 序列化的 Python 值。"""
    if obj is None:
        return None
    return _adapter(tp or type(obj)).dump_python(obj, mode="json")


def dumps(obj: Any, tp: Any | None = None) -> str | None:
    if obj is None:
        return None
    return json.dumps(to_jsonable(obj, tp), ensure_ascii=False, separators=(",", ":"))


def loads(tp: type[T] | Any, raw: str | bytes | None) -> T | None:
    if raw is None:
        return None
    return _adapter(tp).validate_python(json.loads(raw))


def from_jsonable(tp: type[T] | Any, value: Any) -> T:
    return _adapter(tp).validate_python(value)


def jdump(value: Any) -> str:
    """普通 Python 值（dict / list / 标量）→ JSON 文本。"""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=_default)


def jload(raw: str | None, default: Any = None) -> Any:
    if raw is None or raw == "":
        return default
    return json.loads(raw)


def _default(o: Any) -> Any:
    try:
        return to_jsonable(o)
    except Exception as exc:  # noqa: BLE001
        raise TypeError(f"not JSON serializable: {type(o)!r}") from exc
