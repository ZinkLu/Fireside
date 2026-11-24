"""Bounded retry and backoff for transient provider failures."""

from __future__ import annotations

import asyncio
import inspect
import logging
import random
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass

logger = logging.getLogger(__name__)

#: Tests can replace asyncio.sleep with a synchronous callback that records delays.
Sleep = Callable[[float], Awaitable[None] | None]


@dataclass(frozen=True, kw_only=True)
class RetryPolicy:
    max_retries: int = 3
    base_delay_s: float = 1.0
    jitter: float = 0.2
    max_retry_after_s: float = 30.0


def retry_schedule(policy: RetryPolicy, rng: random.Random | None = None) -> Iterator[float]:
    """Return the delays for the configured retry budget."""
    r = rng or random.Random()  # noqa: S311 - Retry jitter does not require cryptographic randomness.
    for k in range(policy.max_retries):
        base = policy.base_delay_s * (2**k)
        if policy.jitter:
            base *= 1 + r.uniform(-policy.jitter, policy.jitter)
        yield max(0.0, base)


def delay_for(policy: RetryPolicy, scheduled: float, retry_after_s: float | None) -> float:
    """Select the delay for this failure and attempt."""
    if retry_after_s is not None:
        return min(max(retry_after_s, 0.0), policy.max_retry_after_s)
    return scheduled


async def default_sleep(seconds: float) -> None:
    if seconds > 0:
        await asyncio.sleep(seconds)


async def pause(sleep: Sleep, seconds: float) -> None:
    """Wait between provider attempts."""
    result = sleep(seconds)
    if inspect.isawaitable(result):
        await result
