"""异步作业轮询（Replicate / ComfyUI / 长任务）：间隔可配、超时、每次轮询回调进度。"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import TypeVar

from fireside_llm.errors import ProviderTransient

logger = logging.getLogger(__name__)

T = TypeVar("T")


def poll_until(
    check: Callable[[], T | None],
    *,
    provider: str,
    interval_s: float,
    timeout_s: float,
    sleep: Callable[[float], None],
    on_tick: Callable[[int], None] | None = None,
) -> T:
    """反复 ``check()`` 直到返回非 None；超时抛 ``ProviderTransient(kind="timeout")``。"""
    deadline = time.monotonic() + timeout_s
    ticks = 0
    while True:
        result = check()
        if result is not None:
            return result
        ticks += 1
        if on_tick is not None:
            on_tick(ticks)
        if time.monotonic() >= deadline:
            logger.warning("polling %s timed out after %d tick(s)", provider, ticks)
            raise ProviderTransient(provider, "generation timed out", kind="timeout")
        sleep(interval_s)
