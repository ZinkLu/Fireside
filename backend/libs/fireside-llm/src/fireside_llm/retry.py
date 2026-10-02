"""重试原语（02-llm.md §4.5）：指数退避 ± 抖动，遵守 retry-after（有上限）。mediagen 复用。"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass

logger = logging.getLogger(__name__)

Sleep = Callable[[float], None]


@dataclass(frozen=True, kw_only=True)
class RetryPolicy:
    max_retries: int = 3
    base_delay_s: float = 1.0
    jitter: float = 0.2
    max_retry_after_s: float = 30.0


def retry_schedule(policy: RetryPolicy, rng: random.Random | None = None) -> Iterator[float]:
    """依次给出第 1..max_retries 次重试前的等待秒数：base·2^k ± jitter。"""
    r = rng or random.Random()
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


def default_sleep(seconds: float) -> None:
    if seconds > 0:
        time.sleep(seconds)
