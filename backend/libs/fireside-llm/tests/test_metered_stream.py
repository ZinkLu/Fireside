"""流式网关的真实模型协议、取消/失败计费与不重复发请求。"""

import asyncio

import pytest
from fireside_llm import CallContext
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
                    [ModelRequest(parts=[UserPromptPart(content="请介绍这个世界")])],
                    meter.settings,
                    ModelRequestParameters(),
                ) as stream:
                    async for event in stream:
                        seen.append(event)
                        if len(seen) == 2:
                            raise expected("中途停止")
        assert len(seen) == 2
        records = await usage_rows(env)
        assert len(records) == 1
        assert records[0].outcome == ("cancelled" if failure == "cancel" else "failed")
        assert records[0].tokens_in > 0 and records[0].tokens_out > 0
        assert meter.requests == 1
        assert meter.usage is not None and meter.usage.tokens_out == records[0].tokens_out
    finally:
        gateway.close()
