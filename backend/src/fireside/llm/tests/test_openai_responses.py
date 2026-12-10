"""The OpenAI adapter boundary at the metered gateway: settings, accounting and failure handling.

Every official OpenAI model uses the Responses API, for every purpose and reasoning setting. Every OpenAI-compatible
endpoint uses Chat Completions, even when it serves an OpenAI model name. A failed request stays on its API.
"""

import json

import httpx
import pytest
from fireside_kernel.errors import ErrorCode, ProviderError, ValidationError
from fireside_llmkit.sdk import openai_model
from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel
from pydantic_ai.providers.openai import OpenAIProvider

from fireside.llm import _pai
from fireside.llm.config import LlmConfig, ModelConfig, ModelDefaults, ProviderConfig
from fireside.llm.secrets import InMemorySecretsStore
from fireside.models.llm import DECISION_PURPOSES, CallContext, Message, Purpose
from tests.support.openai_responses import REASONING_EFFORT, THINKING, THINKING_IDS, function_call, responses_reply


class Ruling(BaseModel):
    result: str


def official_config(
    model: str | None = None,
    *,
    thinking: bool | None = None,
    base_url: str | None = None,
    timeout_s: float | None = None,
    cheap: str = "openai:gpt-6-luna",
    models: dict[str, ModelConfig] | None = None,
) -> LlmConfig:
    default = model or "openai:gpt-6.1-sol"
    entries = models or {
        model_id: ModelConfig(provider="openai", model=model_id.partition(":")[2])
        for model_id in dict.fromkeys((default, cheap))
    }
    return LlmConfig(
        model=model,
        thinking=thinking,
        providers={"openai": ProviderConfig(kind="openai", base_url=base_url, timeout_s=timeout_s)},
        models=entries,
        slots=ModelDefaults(default=default, cheap=cheap),
    )


def compatible_gateway(make_gateway, model_name: str, handler, *, thinking: bool | None = None):
    """A workspace whose default model is an OpenAI model name served by an OpenAI-compatible endpoint."""
    model_id = f"proxy:{model_name}"
    config = LlmConfig(
        thinking=thinking,
        providers={"proxy": ProviderConfig(kind="openai_compatible", base_url="https://proxy.example/v1", local=False)},
        models={model_id: ModelConfig(provider="proxy", model=model_name, tools=True)},
        slots=ModelDefaults(default=model_id),
    )
    gateway = make_gateway(
        config, secrets=InMemorySecretsStore({"proxy": "test-proxy-key"}), transport=httpx.MockTransport(handler)
    )
    return gateway


def chat_reply(body: dict, message: dict) -> httpx.Response:
    finish = "tool_calls" if message.get("tool_calls") else "stop"
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 1700000000,
            "model": body["model"],
            "choices": [{"index": 0, "message": {"role": "assistant", **message}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
        },
    )


@pytest.mark.parametrize("thinking", THINKING, ids=THINKING_IDS)
@pytest.mark.parametrize("model", list(REASONING_EFFORT))
async def test_responses_streams_native_output_and_meters_cached_input(make_gateway, env, usage_rows, model, thinking):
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
        official_config(f"openai:{model}", thinking=thinking, base_url="https://proxy.example/v1", timeout_s=27),
        secrets=InMemorySecretsStore({"openai": "test-key"}),
        transport=httpx.MockTransport(reply),
    )
    chunks = []
    out, usage = await gw.call(
        Purpose.summary_draft,
        [Message(role="user", content="Rule.")],
        ctx=CallContext(),
        output_schema=Ruling,
        max_tokens=256,
        on_output=chunks.append,
    )
    assert out == Ruling(result="Pass") and len(chunks) >= 2 and json.loads(chunks[-1]) == out.model_dump()
    # The transient failure is retried on the Responses API with the same request.
    assert len(gw.sleeps) == 1 and len(attempts) == 2 and attempts[0] == attempts[1]
    body = attempts[-1]
    assert body["stream"] and body["max_output_tokens"] == 256 and body["store"] is False
    assert body.get("reasoning", {}).get("effort") == REASONING_EFFORT[model][thinking]
    assert body["text"]["format"]["type"] == "json_schema" and body["text"]["format"]["strict"]
    assert (usage.tokens_in, usage.tokens_out, usage.tokens_cache_read) == (120, 9, 80)
    [row] = await usage_rows(env)
    assert (row.tokens_in, row.tokens_out, row.tokens_cache_read, row.outcome) == (120, 9, 80, "ok")
    assert usage.cost_usd_micros == row.cost_usd_micros == gw.catalog.require(row.model).call_cost(120, 9, 80)


@pytest.mark.parametrize("thinking", THINKING, ids=THINKING_IDS)
async def test_every_purpose_builds_the_adapter_of_its_provider(make_gateway, thinking):
    official = make_gateway(official_config(thinking=thinking), secrets=InMemorySecretsStore({"openai": "test-key"}))
    assert official.router.effective_defaults() == ModelDefaults(
        default="openai:gpt-6.1-sol", cheap="openai:gpt-6-luna"
    )
    compatible = compatible_gateway(make_gateway, "gpt-6.1-sol", lambda _: pytest.fail("No request expected"))
    for gateway, adapter in ((official, OpenAIResponsesModel), (compatible, OpenAIChatModel)):
        # A decision purpose has no text model, so it builds no adapter at all.
        for purpose in set(Purpose) - DECISION_PURPOSES:
            async with gateway.metered(purpose, CallContext(game_id="gam_table", seat_id="seat_one")) as meter:
                assert isinstance(meter.model, _pai.MeteredModel)
                assert type(meter.model.wrapped) is adapter, purpose


@pytest.mark.parametrize("thinking", THINKING, ids=THINKING_IDS)
@pytest.mark.parametrize("model", list(REASONING_EFFORT))
async def test_a_compatible_endpoint_runs_a_tool_loop_over_chat_completions_for_an_openai_model_name(
    make_gateway, model, thinking
):
    requests = []
    replies = iter(
        [
            {"tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "lookup", "arguments": "{}"}}]},
            {"content": "Found it."},
        ]
    )

    def reply(request):
        requests.append(request)
        return chat_reply(json.loads(request.content), next(replies))

    gw = compatible_gateway(make_gateway, model, reply, thinking=thinking)

    def lookup() -> str:
        return "found"

    async with gw.metered(Purpose.gm_turn, CallContext()) as m:
        result = await Agent(m.model, tools=[lookup]).run("Look it up.", model_settings=m.settings)
    assert result.output == "Found it."
    assert [str(r.url) for r in requests] == ["https://proxy.example/v1/chat/completions"] * 2
    first, second = (json.loads(r.content) for r in requests)
    assert first["model"] == model and first["tools"][0]["function"]["name"] == "lookup"
    assert second["messages"][-1] == {"role": "tool", "tool_call_id": "call_1", "content": "found"}


@pytest.mark.parametrize(
    ("model", "thinking"), [(None, None), ("openai:gpt-6-luna", None), ("openai:gpt-6-luna", True)]
)
async def test_preflight_rejection_reports_the_sdk_cause_without_retry_or_http(
    make_gateway, monkeypatch, model, thinking
):
    # The official provider no longer builds Chat Completions models; one still raises the SDK's own preflight
    # rejection for tools with reasoning on.
    def legacy_chat(model_name, **kwargs):
        client = openai_model(model_name, **kwargs).client
        return OpenAIChatModel(model_name, provider=OpenAIProvider(openai_client=client))

    monkeypatch.setattr(_pai, "openai_model", legacy_chat)
    gw = make_gateway(
        official_config(model, thinking=thinking),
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

    gw = make_gateway(
        official_config(), secrets=InMemorySecretsStore({"openai": key}), transport=httpx.MockTransport(reject)
    )
    with pytest.raises(ProviderError, match=code) as caught:
        await gw.call(Purpose.gm_turn, [Message(role="user", content="Begin.")], ctx=CallContext())
    assert paths == ["/v1/responses"] and gw.sleeps == []
    assert caught.value.code == ErrorCode.E_PROVIDER_REJECTED and caught.value.details["status"] == status
    assert key not in caught.value.message and key not in caught.value.details["provider_message"]


@pytest.mark.parametrize(("status", "transient", "reason"), [(400, False, "request"), (503, True, "server_error")])
async def test_a_compatible_endpoint_failure_stays_on_chat_completions(make_gateway, status, transient, reason):
    paths = []

    def fail(request):
        paths.append(request.url.path)
        return httpx.Response(status, json={"error": {"message": "Check the tools."}})

    gw = compatible_gateway(make_gateway, "gpt-6.1-sol", fail)
    with pytest.raises(ProviderError) as caught:
        await gw.call(Purpose.gm_turn, [Message(role="user", content="Begin.")], ctx=CallContext())
    retries = gw.retry_policy.max_retries if transient else 0
    assert paths == ["/v1/chat/completions"] * (1 + retries) and len(gw.sleeps) == retries
    details = caught.value.details
    assert caught.value.code == ErrorCode.E_PROVIDER_REJECTED and "Check the tools" in details["provider_message"]
    assert (details["status"], details["reason"]) == (status, reason)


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
        official_config(), secrets=InMemorySecretsStore({"openai": "test-key"}), transport=httpx.MockTransport(reject)
    )
    chunks = []
    with pytest.raises(ProviderError, match="Check the requested tool") as caught:
        await gw.call(
            Purpose.gm_turn, [Message(role="user", content="Begin.")], ctx=CallContext(), on_output=chunks.append
        )
    assert chunks and caught.value.code == ErrorCode.E_PROVIDER_REJECTED
    assert paths == ["/v1/responses"] and not gw.sleeps


def test_explicit_slots_never_auto_select_or_skip_a_tool_less_model(make_gateway):
    entries = {
        model_id: ModelConfig(provider="openai", model=model_id.partition(":")[2], tools=False)
        for model_id in ("openai:gpt-6.1-sol", "openai:gpt-6-luna")
    }
    gw = make_gateway(official_config(models=entries), secrets=InMemorySecretsStore({"openai": "test-key"}))
    assert gw.router.effective_defaults() == ModelDefaults(default="openai:gpt-6.1-sol", cheap="openai:gpt-6-luna")
    with pytest.raises(ValidationError, match="tools capability"):
        gw.require_tool_model("openai:gpt-6.1-sol")


async def test_an_official_tool_loop_replays_its_reasoning_and_calls_over_responses(make_gateway):
    bodies = []
    replies = iter([function_call("lookup", {}), "Found it."])

    def reply(request):
        assert request.url.path == "/v1/responses"
        body = json.loads(request.content)
        bodies.append(body)
        return responses_reply(body, next(replies))

    gw = make_gateway(
        official_config("openai:gpt-6-luna", thinking=False),
        secrets=InMemorySecretsStore({"openai": "test-key"}),
        transport=httpx.MockTransport(reply),
    )

    def lookup() -> str:
        return "found"

    async with gw.metered(Purpose.gm_turn, CallContext()) as m:
        result = await Agent(m.model, tools=[lookup]).run("Look it up.", model_settings=m.settings)
    assert result.output == "Found it."
    first, second = bodies
    assert first["tools"][0]["name"] == "lookup" and first["reasoning"]["effort"] == "none"
    reasoning, call, returned = second["input"][-3:]
    assert reasoning["type"] == "reasoning" and reasoning["encrypted_content"] == "opaque-test-signature"
    assert call["call_id"] == returned["call_id"] == "call_lookup" and returned["output"] == "found"
