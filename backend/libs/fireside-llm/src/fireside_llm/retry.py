"""重试原语（02-llm.md §4.5）：指数退避 ± 抖动，遵守 retry-after（有上限）。mediagen 复用。"""

from __future__ import annotations

import asyncio
import inspect
import logging
import random
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass

logger = logging.getLogger(__name__)

#: 等待函数：异步（缺省 ``asyncio.sleep``）；测试可以传同步函数记录等待秒数（``sleeps.append``）。
Sleep = Callable[[float], Awaitable[None] | None]


@dataclass(frozen=True, kw_only=True)
class RetryPolicy:
    max_retries: int = 3
    base_delay_s: float = 1.0
    jitter: float = 0.2
    max_retry_after_s: float = 30.0


def retry_schedule(policy: RetryPolicy, rng: random.Random | None = None) -> Iterator[float]:
    """依次给出第 1..max_retries 次重试前的等待秒数：base·2^k ± jitter。"""
    r = rng or random.Random()  # noqa: S311  退避抖动，非安全用途
    for k in range(policy.max_retries):
        base = policy.base_delay_s * (2**k)
        if policy.jitter:
            base *= 1 + r.uniform(-policy.jitter, policy.jitter)
        yield max(0.0, base)


def delay_for(policy: RetryPolicy, scheduled: float, retry_after_s: float | None) -> float:
    """有 retry-after 时遵守它（上限 ``max_retry_after_s``），否则用退避值。"""
    if retry_after_s is not None:
        return min(max(retry_after_s, 0.0), policy.max_retry_after_s)
    return scheduled


async def default_sleep(seconds: float) -> None:
    if seconds > 0:
        await asyncio.sleep(seconds)


async def pause(sleep: Sleep, seconds: float) -> None:
    """调用 ``sleep``：异步的就等它，同步的直接调用（测试替身）。"""
    result = sleep(seconds)
    if inspect.isawaitable(result):
        await result
