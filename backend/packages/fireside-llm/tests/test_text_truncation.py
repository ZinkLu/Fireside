"""Provider finish reasons and accounting in a metered session."""

from __future__ import annotations

import json

import httpx
import pytest
from tests.support.metered import run_metered
from fireside_kernel.errors import ErrorCode, ProviderError
from fireside_models.llm import CallContext, UsageQuery
from fireside_llm.secrets import InMemorySecretsStore
from fireside_llm.config import LlmConfig
from fireside_llm.gateway import build_gateway
from fireside_store.orm.session import close_current_session
from fireside_store.orm.transaction import transaction_scope
from tests.support.env import make_env
from pydantic import BaseModel
from pydantic_ai import Agent

SHORT = "Mara pushed the bowl half"
FULL = "Mara pushed the bowl half an inch across the table."
CTX = CallContext(job_id="job_truncation")
PROMPT = "Summarize the action."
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
                    "deepseek": {
                        "kind": "openai_compatible",
                        "base_url": "https://api.deepseek.com/beta",
                    }
                },
                "models": {
                    "deepseek:deepseek-flash": {
                        "provider": "deepseek",
                        "model": "deepseek-flash",
                        "tools": True,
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
        return await repos.usage.list(UsageQuery(job_id=CTX.job_id), limit=100)


@pytest.mark.parametrize("reason", ["stop", None, MISSING], ids=["stop", "null", "missing"])
async def test_only_explicit_length_is_rejected_and_text_is_unchanged(text_gateway, text_env, reason):
    text = f"  {SHORT}\n"
    gateway, requests = text_gateway([completion(text, reason)])
    result, usage = await run_metered(gateway, "rule_sandbox", PROMPT, ctx=CTX, max_tokens=600)
    assert result == text and len(requests) == 1
    assert usage.tokens_out == 600  # Reaching the requested limit alone is not a truncation signal.
    assert (await rows(text_env))[0].outcome == "ok"


async def test_unknown_finish_reason_is_not_treated_as_length_truncation(text_gateway, text_env):
    gateway, requests = text_gateway([completion(SHORT, "vendor_future_reason")])
    result, _ = await run_metered(gateway, "rule_sandbox", PROMPT, ctx=CTX, max_tokens=600)
    assert result == SHORT and len(requests) == 1
    assert (await rows(text_env))[0].outcome == "ok"


async def test_empty_length_keeps_sdk_failure_behavior(text_gateway, text_env):
    gateway, requests = text_gateway([completion("", "length")])
    with pytest.raises(ProviderError) as caught:
        await run_metered(gateway, "rule_sandbox", PROMPT, ctx=CTX, max_tokens=600)
    assert caught.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID and len(requests) == 1
    assert (await rows(text_env))[0].outcome == "failed"


class Reply(BaseModel):
    text: str


@pytest.mark.parametrize("reason", ["tool_calls", "length"])
async def test_valid_structured_output_keeps_existing_behavior(text_gateway, text_env, reason):
    gateway, requests = text_gateway([completion(FULL, reason, structured=True)])
    result, _ = await run_metered(gateway, "rule_sandbox", PROMPT, ctx=CTX, output_model=Reply, max_tokens=600)
    assert result == Reply(text=FULL) and len(requests) == 1
    assert requests[0]["tools"][0]["function"]["strict"] is True
    assert (await rows(text_env))[0].outcome == "ok"


async def test_direct_metered_structured_agent_is_unchanged(text_gateway, text_env):
    gateway, requests = text_gateway([completion(FULL, "length", structured=True)])
    async with gateway.metered("rule_sandbox", CTX, output_model=Reply, max_tokens=600) as meter:
        agent = Agent(meter.model, output_type=meter.output_spec(Reply), retries={"tools": 0, "output": 1})
        result = await agent.run("Summarize.", model_settings=meter.settings)
    assert result.output == Reply(text=FULL) and len(requests) == 1
    assert (await rows(text_env))[0].outcome == "ok"
