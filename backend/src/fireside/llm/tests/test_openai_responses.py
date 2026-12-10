"""Responses settings, accounting and failure handling at the metered gateway."""

import json

import httpx
import pytest
from fireside_kernel.errors import ErrorCode, ProviderError
from fireside_llmkit.sdk import openai_chat_model
from pydantic import BaseModel
from pydantic_ai import Agent

from fireside.llm import _pai
from fireside.llm.config import LlmConfig, ModelOverride, ProviderEndpoint, ProvidersConfig
from fireside.llm.secrets import InMemorySecretsStore
from fireside.models.llm import CallContext, Message, Purpose
from tests.support.openai_responses import responses_reply


class Ruling(BaseModel):
    result: str


@pytest.mark.parametrize(("thinking", "effort"), [(None, None), (True, "medium"), (False, "low")])
async def test_responses_streams_native_output_and_meters_cached_input(make_gateway, env, usage_rows, thinking, effort):
    attempts = []

    def reply(request):
        assert str(request.url) == "https://proxy.example/v1/responses"
        body = json.loads(request.content)
        attempts.append(body)
        assert float(request.headers["x-stainless-read-timeout"]) == 27
        if len(attempts) == 1:
            return httpx.Response(503, json={"error": {"message": "try again"}})
        return responses_reply(body, '{"result":"Pass"}')

    gw = make_gateway(
        LlmConfig(
            model="openai:gpt-6-astra",
            thinking=thinking,
            providers=ProvidersConfig(openai=ProviderEndpoint(base_url="https://proxy.example/v1", timeout_s=27)),
        ),
        secrets=InMemorySecretsStore({"openai": "test-key"}),
        transport=httpx.MockTransport(reply),
    )
    chunks = []
    out, usage = await gw.call(
        Purpose.channel_judge,
        [Message(role="user", content="Rule.")],
        ctx=CallContext(),
        output_schema=Ruling,
        max_tokens=256,
        on_output=chunks.append,
    )
    assert out == Ruling(result="Pass") and len(chunks) >= 2 and json.loads(chunks[-1]) == out.model_dump()
    assert len(gw.sleeps) == 1 and len(attempts) == 2 and attempts[0] == attempts[1]
    body = attempts[-1]
    assert body["stream"] and body["max_output_tokens"] == 256 and body.get("reasoning", {}).get("effort") == effort
    assert body["text"]["format"]["type"] == "json_schema" and body["text"]["format"]["strict"]
    assert (usage.tokens_in, usage.tokens_out, usage.tokens_cache_read) == (120, 9, 80)
    [row] = await usage_rows(env)
    assert (row.tokens_in, row.tokens_out, row.tokens_cache_read, row.outcome) == (120, 9, 80, "ok")
    assert usage.cost_usd_micros == row.cost_usd_micros == gw.catalog.require(row.model).call_cost(120, 9, 80)


@pytest.mark.parametrize(
    ("model", "thinking"), [(None, None), ("openai:gpt-6-luna", None), ("openai:gpt-6-luna", True)]
)
async def test_preflight_rejection_reports_the_sdk_cause_without_retry_or_http(
    make_gateway, monkeypatch, model, thinking
):
    # Reproduce the old adapter mismatch using the real Chat Completions preflight.
    def legacy_chat(model_name, *, thinking, **kwargs):
        return openai_chat_model(model_name, **kwargs)

    monkeypatch.setattr(_pai, "openai_model", legacy_chat)
    gw = make_gateway(
        LlmConfig(model=model, thinking=thinking),
        secrets=InMemorySecretsStore({"openai": "test-key"}),
        transport=httpx.MockTransport(lambda _: pytest.fail("Rejected request reached HTTP")),
    )

    def lookup() -> str:
        return "found"

    with pytest.raises(ProviderError, match="OpenAIResponsesModel") as caught:
        async with gw.metered(Purpose.gm_prep, CallContext()) as m:
            await Agent(m.model, tools=[lookup]).run("Look it up.", model_settings=m.settings)
    assert gw.sleeps == []
    assert caught.value.code == ErrorCode.E_PROVIDER_REJECTED
    assert caught.value.details["reason"] == "request"
    assert "reasoning" in caught.value.details["provider_message"]


@pytest.mark.parametrize(("status", "code"), [(400, "invalid_request_error"), (429, "insufficient_quota")])
async def test_responses_rejection_stays_on_responses_and_surfaces_the_redacted_cause(make_gateway, status, code):
    paths = []
    key = "test-key-to-redact"

    def reject(request):
        paths.append(request.url.path)
        return httpx.Response(status, json={"error": {"code": code, "message": f"{code} on account {key}"}})

    gw = make_gateway(LlmConfig(), secrets=InMemorySecretsStore({"openai": key}), transport=httpx.MockTransport(reject))
    with pytest.raises(ProviderError, match=code) as caught:
        await gw.call(Purpose.gm_turn, [Message(role="user", content="Begin.")], ctx=CallContext())
    assert paths == ["/v1/responses"] and gw.sleeps == []
    assert caught.value.code == ErrorCode.E_PROVIDER_REJECTED and caught.value.details["status"] == status
    assert key not in caught.value.message and key not in caught.value.details["provider_message"]


async def test_rejection_after_a_stream_opens_preserves_the_cause_and_does_not_replay_it(make_gateway):
    paths = []

    def reject(request):
        paths.append(request.url.path)
        body = json.loads(request.content)
        events, _ = responses_reply(body, "Begin.").text.rsplit("event: response.completed", 1)
        error = {
            "type": "error",
            "code": "invalid_request_error",
            "message": "Check the requested tool.",
            "param": "tools",
            "sequence_number": 6,
        }
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=f"{events}event: error\ndata: {json.dumps(error)}\n\n",
        )

    gw = make_gateway(
        LlmConfig(), secrets=InMemorySecretsStore({"openai": "test-key"}), transport=httpx.MockTransport(reject)
    )
    chunks = []
    with pytest.raises(ProviderError, match="Check the requested tool") as caught:
        await gw.call(
            Purpose.gm_turn, [Message(role="user", content="Begin.")], ctx=CallContext(), on_output=chunks.append
        )
    assert chunks and caught.value.code == ErrorCode.E_PROVIDER_REJECTED
    assert paths == ["/v1/responses"] and not gw.sleeps


def test_automatic_default_skips_models_without_tools_but_cheap_slot_allows_them(make_gateway):
    text_only = ModelOverride(capabilities=["streaming"])
    gw = make_gateway(
        LlmConfig(models={"openai:gpt-6.1-sol": text_only, "openai:gpt-6-luna": text_only}),
        secrets=InMemorySecretsStore({"openai": "test-key"}),
    )
    assert gw.router.effective_defaults().default == "openai:gpt-6-astra"
    assert gw.router.effective_defaults().cheap == "openai:gpt-6-luna"
