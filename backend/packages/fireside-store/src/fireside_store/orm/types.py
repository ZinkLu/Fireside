"""SQLite types for UTC timestamps, flags and typed JSON."""

from __future__ import annotations

from datetime import UTC, datetime
from functools import lru_cache
from typing import Any, Generic, TypeVar, cast, override

from pydantic import TypeAdapter
from sqlalchemy import Dialect, Integer, Text
from sqlalchemy.types import TypeDecorator

T = TypeVar("T")


def to_iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def from_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


class UtcDateTime(TypeDecorator[datetime]):
    """Serialize aware timestamps in UTC."""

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
    """Represent Boolean values as SQLite integers."""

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
    """Reuse the Pydantic adapter for each stored type."""
    return TypeAdapter(cast(Any, tp))


class JsonOf(TypeDecorator[T], Generic[T]):
    """Validate JSON at the SQL to domain boundary."""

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
        return _adapter(self.tp).validate_json(value, context={"stored": True})

    @override
    def __repr__(self) -> str:
        return f"JsonOf({getattr(self.tp, '__name__', repr(self.tp))})"


__all__ = ["IntBool", "JsonOf", "UtcDateTime", "from_iso", "to_iso"]
