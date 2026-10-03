"""dataclass ↔ JSON 编解码（pydantic TypeAdapter；领域实体是 frozen dataclass）。"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from pydantic import TypeAdapter


@lru_cache(maxsize=512)
def _adapter(tp: object) -> TypeAdapter[Any]:
    """``tp`` 是类型表达式（类、``X | None``、``tuple[str, ...]`` 等），Python 尚无 TypeForm，故用 ``object``。"""
    return TypeAdapter(tp)


def to_jsonable(obj: object, tp: object | None = None) -> object:
    """转为可 JSON 序列化的 Python 值。"""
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


def from_jsonable[T](tp: type[T], value: object) -> T:
    return _adapter(tp).validate_python(value)


def jdump(value: object) -> str:
    """普通 Python 值（dict / list / 标量）→ JSON 文本。"""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=_default)


def jload(raw: str | None, default: object = None) -> Any:  # noqa: ANN401 - JSON 解码结果形状由调用方决定
    if raw is None or raw == "":
        return default
    return json.loads(raw)


def _default(o: object) -> object:
    try:
        return to_jsonable(o)
    except Exception as exc:  # noqa: BLE001
        raise TypeError(f"not JSON serializable: {type(o)!r}") from exc
