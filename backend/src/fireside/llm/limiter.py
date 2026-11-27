"""Concurrency and request rate limits per provider."""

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
