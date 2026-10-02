"""每提供方并发上限（02-llm.md §4.4 e）：超出则排队等待，不丢弃。mediagen 复用（缺省 2）。

异步信号量：等待名额时让出事件循环（同步信号量会把整个循环卡死——持有名额的那次调用也在同一个循环里等网络）。
信号量在第一次使用时绑定到当前事件循环，所以一个网关只在一个事件循环里用（服务进程 / CLI 的 ``asyncio.run``）。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager

logger = logging.getLogger(__name__)


class ProviderLimiter:
    def __init__(self, default_limit: int = 4, limits: Mapping[str, int] | None = None) -> None:
        self.default_limit = max(1, default_limit)
        self._limits = dict(limits or {})
        self._sems: dict[str, asyncio.Semaphore] = {}

    def limit_of(self, provider: str) -> int:
        return max(1, self._limits.get(provider, self.default_limit))

    def set_limit(self, provider: str, limit: int) -> None:
        self._limits[provider] = limit
        self._sems.pop(provider, None)

    def _sem(self, provider: str) -> asyncio.Semaphore:
        sem = self._sems.get(provider)
        if sem is None:
            sem = asyncio.Semaphore(self.limit_of(provider))
            self._sems[provider] = sem
        return sem

    @asynccontextmanager
    async def slot(self, provider: str) -> AsyncGenerator[None]:
        sem = self._sem(provider)
        if sem.locked():
            logger.debug("provider %s at concurrency limit %d; waiting", provider, self.limit_of(provider))
        async with sem:
            yield
