"""Streaming protocol and billing for interrupted and failed requests."""

import asyncio

import pytest
from fireside_kernel.errors import ErrorCode, ProviderError
from fireside_models.llm import CallContext
from fireside.llm.config import LlmConfig
from pydantic_ai.messages import UserPromptPart, ModelRequest
from pydantic_ai.models import ModelRequestParameters


@pytest.mark.parametrize("failure", ["cancel", "error"])
async def test_partial_stream_is_metered_once_when_cancelled_or_failed(make_gateway, usage_rows, env, failure):
    gateway = make_gateway()
    seen = []
    expected = asyncio.CancelledError if failure == "cancel" else RuntimeError
    try:
        with pytest.raises(expected):
            async with gateway.metered("authoring_chat", CallContext()) as meter:
                async with meter.model.request_stream(
                    [ModelRequest(parts=[UserPromptPart(content="Please describe this world.")])],
                    meter.settings,
                    ModelRequestParameters(),
                ) as stream:
                    async for event in stream:
                        seen.append(event)
                        if len(seen) == 2:
                            raise expected("Stopped during streaming")
        assert len(seen) == 2
        records = await usage_rows(env)
        assert len(records) == 1
        assert records[0].outcome == ("cancelled" if failure == "cancel" else "failed")
        assert records[0].tokens_in > 0 and records[0].tokens_out > 0
        assert meter.requests == 1
        assert meter.usage is not None and meter.usage.tokens_out == records[0].tokens_out
    finally:
        gateway.close()


async def _stream_forever(gateway, *, timeout_s: float) -> None:
    async with gateway.metered("authoring_chat", CallContext(), timeout_s=timeout_s) as meter:
        async with meter.model.request_stream(
            [ModelRequest(parts=[UserPromptPart(content="Describe this world.")])],
            meter.settings,
            ModelRequestParameters(),
        ) as stream:
            async for _event in stream:
                while True:
                    await asyncio.sleep(0.01)


@pytest.mark.parametrize(
    ("deadline_s", "timeout_s", "expected_s"),
    [(0.2, 0.05, 0.2), (0.6, 0.05, 0.6), (0.05, 0.4, 0.4)],
)
async def test_deadline_s_sets_the_total_deadline(make_gateway, deadline_s, timeout_s, expected_s):
    gateway = make_gateway(LlmConfig(model="test", deadline_s=deadline_s))
    loop = asyncio.get_running_loop()
    started = loop.time()
    try:
        with pytest.raises(ProviderError) as caught:
            await _stream_forever(gateway, timeout_s=timeout_s)
        elapsed = loop.time() - started
        assert caught.value.details["reason"] == "timeout"
        assert expected_s <= elapsed < expected_s + 0.5
    finally:
        gateway.close()


async def test_total_deadline_stops_a_live_stream_and_releases_its_slot(make_gateway, usage_rows, env):
    gateway = make_gateway(LlmConfig(model="test", deadline_s=0.3))
    gateway.limiter.set_limit("test", 1)
    try:
        with pytest.raises(ProviderError) as caught:
            async with gateway.metered("authoring_chat", CallContext(), timeout_s=0.1) as meter:
                async with meter.model.request_stream(
                    [ModelRequest(parts=[UserPromptPart(content="Describe this world.")])],
                    meter.settings,
                    ModelRequestParameters(),
                ) as stream:
                    async for event in stream:
                        while True:
                            await asyncio.sleep(0.01)
        assert caught.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE
        assert caught.value.details["reason"] == "timeout"
        records = await usage_rows(env)
        assert len(records) == 1 and records[0].outcome == "failed"
        assert meter.requests == 1
        async with asyncio.timeout(1):
            async with gateway.limiter.slot("test"):
                pass
    finally:
        gateway.close()
