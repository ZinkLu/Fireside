"""异步作业轮询（Replicate / ComfyUI / 长任务）：间隔可配、超时、每次轮询回调进度。等待用 ``asyncio.sleep``。"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

from fireside_llm.errors import ProviderTransient
from fireside_llm.retry import Sleep, default_sleep, pause

logger = logging.getLogger(__name__)

T = TypeVar("T")


async def poll_until(
    check: Callable[[], Awaitable[T | None]],
    *,
    provider: str,
    interval_s: float,
    timeout_s: float,
    sleep: Sleep = default_sleep,
    on_tick: Callable[[int], None] | None = None,
) -> T:
    """反复 ``await check()`` 直到返回非 None；超时抛 ``ProviderTransient(kind="timeout")``。"""
    deadline = time.monotonic() + timeout_s
    ticks = 0
    while True:
        result = await check()
        if result is not None:
            logger.debug("polling %s finished after %d tick(s)", provider, ticks)
            return result
        ticks += 1
        if on_tick is not None:
            on_tick(ticks)
        if time.monotonic() >= deadline:
            logger.warning("polling %s timed out after %d tick(s)", provider, ticks)
            raise ProviderTransient(provider, "generation timed out", kind="timeout")
        await pause(sleep, interval_s)
