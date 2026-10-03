"""列类型（14-store.md §4.2）：时间存 ISO-8601 UTC 文本，结构化列存 JSON 文本但在 Python 侧是**有类型的对象**。

- ``UtcDateTime``：``datetime``（aware UTC）↔ ``"2026-10-02T06:30:17.428897Z"``。
  文本可直接比较排序，触发器也按文本比较。
- ``JsonOf(T)``：任意 pydantic 可校验的类型（frozen dataclass、BaseModel、``tuple[str, ...]``、``list[X]``）
  ↔ JSON 文本。
  实体字段因此是 ``Mapped[Scene | None]`` 而不是 ``Mapped[dict]``——字典只在数据库那一侧存在。
"""

from __future__ import annotations

from datetime import UTC, datetime
from functools import lru_cache
from typing import Any, Generic, TypeVar, override

from pydantic import TypeAdapter
from sqlalchemy import Dialect, Integer, Text
from sqlalchemy.types import TypeDecorator

T = TypeVar("T")


def to_iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def from_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


class UtcDateTime(TypeDecorator[datetime]):
    """aware UTC ``datetime`` ↔ ISO 文本（带 ``Z``）。naive 时间一律拒绝。"""

    impl = Text
    cache_ok = True

    @override
    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> str | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime is not allowed; use clock.now() (aware UTC)")
        return to_iso(value)

    @override
    def process_result_value(self, value: Any, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return from_iso(str(value))


class IntBool(TypeDecorator[bool]):
    """``bool`` ↔ INTEGER 0/1（schema 里的布尔列都是带 ``CHECK (x IN (0,1))`` 的整数）。"""

    impl = Integer
    cache_ok = True

    @override
    def process_bind_param(self, value: bool | None, dialect: Dialect) -> int | None:
        return None if value is None else int(value)

    @override
    def process_result_value(self, value: Any, dialect: Dialect) -> bool | None:
        return None if value is None else bool(value)


@lru_cache(maxsize=512)
def _adapter(tp: object) -> TypeAdapter[Any]:
    """``tp`` 是类型表达式（类、``X | None``、``tuple[str, ...]`` 等），Python 尚无 TypeForm，故用 ``object``。"""
    return TypeAdapter(tp)


class JsonOf(TypeDecorator[T], Generic[T]):
    """有类型的 JSON 列：写入时按 ``tp`` 序列化，读出时按 ``tp`` 校验还原。"""

    impl = Text
    cache_ok = True

    def __init__(self, tp: object) -> None:
        super().__init__()
        self.tp = tp

    @override
    def process_bind_param(self, value: T | None, dialect: Dialect) -> str | None:
        if value is None:
            return None
        return _adapter(self.tp).dump_json(value, by_alias=True).decode("utf-8")

    @override
    def process_result_value(self, value: Any, dialect: Dialect) -> T | None:
        if value is None:
            return None
        return _adapter(self.tp).validate_json(value)

    @override
    def __repr__(self) -> str:
        return f"JsonOf({getattr(self.tp, '__name__', repr(self.tp))})"


__all__ = ["IntBool", "JsonOf", "UtcDateTime", "from_iso", "to_iso"]
