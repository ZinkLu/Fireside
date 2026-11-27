"""Retry schedules, Retry-After handling and per-provider concurrency limits."""

import asyncio
import random

from fireside_llmkit.limiter import ProviderLimiter
from fireside_llmkit.retry import RetryPolicy, default_sleep, delay_for, pause, retry_schedule


def test_schedule_doubles_from_the_base_delay():
    assert list(retry_schedule(RetryPolicy(max_retries=4, base_delay_s=0.5, jitter=0))) == [0.5, 1.0, 2.0, 4.0]
    assert list(retry_schedule(RetryPolicy(max_retries=0))) == []


def test_jitter_stays_in_its_band_and_follows_the_random_source():
    policy = RetryPolicy(max_retries=5, base_delay_s=1.0, jitter=0.2)
    delays = list(retry_schedule(policy, random.Random(7)))
    assert delays == list(retry_schedule(policy, random.Random(7)))
    assert len(delays) == 5
    for k, delay in enumerate(delays):
        assert 0.8 * 2**k <= delay <= 1.2 * 2**k


def test_retry_after_replaces_the_scheduled_delay_up_to_the_cap():
    policy = RetryPolicy(max_retry_after_s=30.0)
    assert delay_for(policy, 2.0, None) == 2.0
    assert delay_for(policy, 2.0, 7.0) == 7.0
    assert delay_for(policy, 2.0, 0.0) == 0.0
    assert delay_for(policy, 2.0, -5.0) == 0.0
    assert delay_for(policy, 2.0, 999.0) == 30.0


async def test_pause_accepts_synchronous_and_asynchronous_sleeps():
    delays = []

    async def asynchronous(seconds: float) -> None:
        delays.append(("async", seconds))

    await pause(lambda seconds: delays.append(("sync", seconds)), 1.5)
    await pause(asynchronous, 2.0)
    assert delays == [("sync", 1.5), ("async", 2.0)]


async def test_default_sleep_waits_for_positive_delays_only():
    loop = asyncio.get_running_loop()
    start = loop.time()
    await default_sleep(0)
    await default_sleep(-1)
    assert loop.time() - start < 0.5
    start = loop.time()
    await default_sleep(0.02)
    assert loop.time() - start >= 0.015


def test_limits_fall_back_to_the_default_and_never_drop_below_one():
    limiter = ProviderLimiter(default_limit=0, limits={"slow": 2, "zero": 0})
    assert limiter.default_limit == 1
    assert (limiter.limit_of("other"), limiter.limit_of("slow"), limiter.limit_of("zero")) == (1, 2, 1)
    assert ProviderLimiter().limit_of("any") == 4


async def peak_concurrency(limiter: ProviderLimiter, provider: str, calls: int) -> int:
    active = peak = 0

    async def call() -> None:
        nonlocal active, peak
        async with limiter.slot(provider):
            active += 1
            peak = max(peak, active)
            for _ in range(3):
                await asyncio.sleep(0)
            active -= 1

    await asyncio.gather(*(call() for _ in range(calls)))
    return peak


async def test_slots_cap_concurrency_per_provider():
    limiter = ProviderLimiter(default_limit=3, limits={"single": 1})
    assert await peak_concurrency(limiter, "single", 5) == 1
    assert await peak_concurrency(limiter, "other", 6) == 3


async def test_a_new_limit_applies_to_later_slots():
    limiter = ProviderLimiter(default_limit=1)
    assert await peak_concurrency(limiter, "acme", 4) == 1
    limiter.set_limit("acme", 2)
    assert limiter.limit_of("acme") == 2
    assert await peak_concurrency(limiter, "acme", 4) == 2


async def test_a_provider_at_its_limit_does_not_hold_up_another():
    limiter = ProviderLimiter(default_limit=1)
    entered = []

    async def use(provider: str) -> None:
        async with limiter.slot(provider):
            entered.append(provider)

    async with limiter.slot("busy"):
        await asyncio.wait_for(use("free"), 1)
        queued = asyncio.create_task(use("busy"))
        await asyncio.sleep(0.01)
        assert entered == ["free"] and not queued.done()
    await asyncio.wait_for(queued, 1)
    assert entered == ["free", "busy"]
