"""Explicit provider truncation uses Gateway.call's existing single output repair."""

from __future__ import annotations

import json

import httpx
import pytest
from fireside_kernel.errors import ErrorCode, ProviderError
from fireside_llm import CallContext, InMemorySecretsStore, LlmConfig, Message, UsageQuery, build_gateway
from fireside_store.orm.session import close_current_session
from fireside_store.orm.transaction import transaction_scope
from fireside_store.testing import make_env
from pydantic import BaseModel
from pydantic_ai import Agent, capture_run_messages
from pydantic_ai.messages import ModelResponse, RetryPromptPart

SHORT = "张三把酒碗往桌心推回半"
FULL = "张三把酒碗往桌心推回半寸。"
CTX = CallContext(run_id="run_truncation")
MESSAGES = [Message("user", "概括发生的动作。")]
MISSING = object()


def completion(content, reason="stop", *, structured=False):
    message = {"role": "assistant", "content": content}
    if structured:
        message = {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "result-1",
                    "type": "function",
                    "function": {"name": "final_result", "arguments": json.dumps({"text": content})},
                }
            ],
        }
    choice = {"index": 0, "message": message}
    if reason is not MISSING:
        choice["finish_reason"] = reason
    return {
        "id": "mock-completion",
        "object": "chat.completion",
        "created": 0,
        "model": "deepseek-flash",
        "choices": [choice],
        "usage": {"prompt_tokens": 100, "completion_tokens": 600, "total_tokens": 700},
    }


@pytest.fixture
async def text_env(tmp_path):
    env = await make_env(tmp_path)
    try:
        yield env
    finally:
        await close_current_session()
        await env.db.dispose()


@pytest.fixture
async def text_gateway(text_env):
    gateways = []

    def make(responses):
        requests = []

        def handle(request):
            assert str(request.url) == "https://api.deepseek.com/beta/chat/completions"
            assert request.method == "POST"
            requests.append(json.loads(request.content))
            assert len(requests) <= len(responses), "unexpected extra request"
            return httpx.Response(200, json=responses[len(requests) - 1])

        config = LlmConfig.model_validate(
            {
                "model": "deepseek:deepseek-flash",
                "load_entry_points": False,
                "retry": {"max_retries": 0},
                "providers": {
                    "compatible": [
                        {
                            "name": "deepseek",
                            "base_url": "https://api.deepseek.com/beta",
                            "discover": False,
                            "models": ["deepseek-flash"],
                            "context_window": 65536,
                        }
                    ]
                },
                "models": {
                    "deepseek:deepseek-flash": {
                        "provider": "openai_compatible:deepseek",
                        "model_name": "deepseek-flash",
                        "capabilities": ["tools"],
                        "context_window": 65536,
                    }
                },
            }
        )
        gateway = build_gateway(
            config,
            repos=text_env.repos,
            transaction=transaction_scope,
            clock=text_env.clock,
            secrets=InMemorySecretsStore({"deepseek": "dummy-test-key"}),
            transport=httpx.MockTransport(handle),
        )
        gateways.append(gateway)
        return gateway, requests

    yield make
    for gateway in gateways:
        gateway.close()


async def rows(env):
    async with env.read() as repos:
        return await repos.usage.list(UsageQuery(run_id=CTX.run_id), limit=100)


async def test_length_repairs_once_with_same_limit_and_one_ledger(text_gateway, text_env):
    gateway, requests = text_gateway([completion(SHORT, "length"), completion(FULL)])
    with capture_run_messages() as messages:
        result, usage = await gateway.call("distill", MESSAGES, ctx=CTX, max_tokens=600)
    assert result == FULL
    assert [request["max_tokens"] for request in requests] == [600, 600]
    assert [m.finish_reason for m in messages if isinstance(m, ModelResponse)] == ["length", "stop"]
    retries = [part for message in messages for part in message.parts if isinstance(part, RetryPromptPart)]
    assert len(retries) == 1 and "更简洁但完整" in retries[0].model_response()
    assert usage.tokens_in == 200 and usage.tokens_out == 1200
    ledger = await rows(text_env)
    assert len(ledger) == 1 and ledger[0].outcome == "repaired"
    assert (ledger[0].tokens_in, ledger[0].tokens_out) == (200, 1200)


async def test_repeated_length_fails_after_one_repair_and_keeps_usage(text_gateway, text_env):
    gateway, requests = text_gateway([completion(SHORT, "length"), completion(SHORT, "length")])
    with pytest.raises(ProviderError) as caught:
        await gateway.call("distill", MESSAGES, ctx=CTX, max_tokens=600)
    assert caught.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID
    assert len(requests) == 2
    ledger = await rows(text_env)
    assert len(ledger) == 1 and ledger[0].outcome == "failed"
    assert (ledger[0].tokens_in, ledger[0].tokens_out) == (200, 1200)


@pytest.mark.parametrize("reason", ["stop", None, MISSING], ids=["stop", "null", "missing"])
async def test_only_explicit_length_is_rejected_and_text_is_unchanged(text_gateway, text_env, reason):
    text = f"  {SHORT}\n"
    gateway, requests = text_gateway([completion(text, reason)])
    result, usage = await gateway.call("distill", MESSAGES, ctx=CTX, max_tokens=600)
    assert result == text and len(requests) == 1
    assert usage.tokens_out == 600  # Reaching the requested limit alone is not a truncation signal.
    assert (await rows(text_env))[0].outcome == "ok"


async def test_unknown_finish_reason_keeps_sdk_rejection_without_output_repair(text_gateway, text_env):
    gateway, requests = text_gateway([completion(SHORT, "vendor_future_reason")])
    with pytest.raises(ProviderError) as caught:
        await gateway.call("distill", MESSAGES, ctx=CTX, max_tokens=600)
    assert caught.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID and len(requests) == 1
    assert (await rows(text_env))[0].outcome == "failed"


async def test_empty_length_keeps_sdk_failure_behavior(text_gateway, text_env):
    gateway, requests = text_gateway([completion("", "length")])
    with pytest.raises(ProviderError) as caught:
        await gateway.call("distill", MESSAGES, ctx=CTX, max_tokens=600)
    assert caught.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID and len(requests) == 1
    assert (await rows(text_env))[0].outcome == "failed"


class Reply(BaseModel):
    text: str


@pytest.mark.parametrize("reason", ["tool_calls", "length"])
async def test_valid_structured_output_keeps_existing_behavior(text_gateway, text_env, reason):
    gateway, requests = text_gateway([completion(FULL, reason, structured=True)])
    result, _ = await gateway.call("summary", MESSAGES, ctx=CTX, output_schema=Reply, max_tokens=600)
    assert result == Reply(text=FULL) and len(requests) == 1
    assert requests[0]["tools"][0]["function"]["strict"] is True
    assert (await rows(text_env))[0].outcome == "ok"


async def test_direct_metered_structured_agent_is_unchanged(text_gateway, text_env):
    gateway, requests = text_gateway([completion(FULL, "length", structured=True)])
    async with gateway.metered("summary", CTX, output_model=Reply, max_tokens=600) as meter:
        agent = Agent(meter.model, output_type=meter.output_spec(Reply), retries={"tools": 0, "output": 1})
        result = await agent.run("总结。", model_settings=meter.settings)
    assert result.output == Reply(text=FULL) and len(requests) == 1
    assert (await rows(text_env))[0].outcome == "ok"
