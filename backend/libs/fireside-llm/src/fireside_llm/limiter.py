"""每提供方并发上限（02-llm.md §4.4 e）：超出则排队等待，不丢弃。mediagen 复用（缺省 2）。"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager

logger = logging.getLogger(__name__)


class ProviderLimiter:
    def __init__(self, default_limit: int = 4, limits: Mapping[str, int] | None = None) -> None:
        self.default_limit = max(1, default_limit)
        self._limits = dict(limits or {})
        self._sems: dict[str, threading.BoundedSemaphore] = {}
        self._lock = threading.Lock()

    def limit_of(self, provider: str) -> int:
        return max(1, self._limits.get(provider, self.default_limit))

    def set_limit(self, provider: str, limit: int) -> None:
        with self._lock:
            self._limits[provider] = limit
            self._sems.pop(provider, None)

    def _sem(self, provider: str) -> threading.BoundedSemaphore:
        with self._lock:
            sem = self._sems.get(provider)
            if sem is None:
                sem = threading.BoundedSemaphore(self.limit_of(provider))
                self._sems[provider] = sem
            return sem

    @contextmanager
    def slot(self, provider: str) -> Iterator[None]:
        sem = self._sem(provider)
        if not sem.acquire(blocking=False):
            logger.debug("provider %s at concurrency limit %d; waiting", provider, self.limit_of(provider))
            sem.acquire()
        try:
            yield
        finally:
            sem.release()
