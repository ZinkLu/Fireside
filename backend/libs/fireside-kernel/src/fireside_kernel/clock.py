"""时钟端口（10-backend/01-kernel.md §4.2）。领域包不直接调用 ``datetime.now()``。"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime:
        """必须返回 tz=UTC 的 aware datetime。"""
        ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class FrozenClock:
    """测试用：时间冻结，``tick`` 前进。"""

    def __init__(self, at: datetime | None = None) -> None:
        self._at = (at or datetime(2026, 1, 1, tzinfo=UTC)).astimezone(UTC)
        self._lock = threading.Lock()

    def now(self) -> datetime:
        with self._lock:
            return self._at

    def tick(self, seconds: float) -> None:
        with self._lock:
            self._at = self._at + timedelta(seconds=seconds)


def iso(dt: datetime | None) -> str | None:
    """ISO-8601 UTC，带 ``Z``。"""
    if dt is None:
        return None
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
