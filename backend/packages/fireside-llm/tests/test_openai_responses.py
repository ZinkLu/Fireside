"""The OpenAI adapter boundary at the metered gateway: settings, accounting and failure handling.

Every official OpenAI model uses the Responses API, for every purpose and reasoning setting. Every OpenAI-compatible
endpoint uses Chat Completions, even when it serves an OpenAI model name. A failed request stays on its API.
"""

import json

import httpx
import pytest
from tests.support.metered import run_metered
from fireside_kernel.errors import ErrorCode, ProviderError, ValidationError
from fireside_llmkit.sdk import openai_model
from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel
from pydantic_ai.providers.openai import OpenAIProvider

from fireside_llm import _pai
from fireside_llm.config import LlmConfig, ModelConfig, ModelDefaults, ProviderConfig
from fireside_llm.secrets import InMemorySecretsStore
from fireside_models.llm import (
    DECISION_PURPOSES,
    CallContext,
    DecisionQuestion,
    DecisionRequest,
    Purpose,
    ReasoningEffort,
)
from tests.support.openai_responses import REASONING_EFFORT, THINKING, THINKING_IDS, function_call, responses_reply


class Ruling(BaseModel):
    result: str


def official_config(
    model: str | None = None,
    *,
    thinking: bool | None = None,
    reasoning_effort: ReasoningEffort | None = None,
    reasoning_efforts: dict[Purpose, ReasoningEffort] | None = None,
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
        reasoning_effort=reasoning_effort,
        reasoning_efforts=reasoning_efforts or {},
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
    out, usage = await run_metered(
        gw,
        Purpose.rule_sandbox,
        "Rule.",
        ctx=CallContext(),
        output_model=Ruling,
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
        await run_metered(gw, Purpose.gm_turn, "Begin.", ctx=CallContext())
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
        await run_metered(gw, Purpose.gm_turn, "Begin.", ctx=CallContext())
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
        await run_metered(gw, Purpose.gm_turn, "Begin.", ctx=CallContext(), on_output=chunks.append)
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


async def test_default_play_reasoning_effort_split_applies_on_openai_responses(make_gateway):
    bodies: list[tuple[str, dict]] = []
    current = {"purpose": ""}

    def reply(request):
        body = json.loads(request.content)
        bodies.append((current["purpose"], body))
        if current["purpose"] == "channel_judge":
            return responses_reply(
                body,
                json.dumps(
                    {
                        "floor": {
                            "choice": "continue_queue",
                            "probabilities": {"gm_intervene": 0.1, "continue_queue": 0.9},
                            "confidence": 0.8,
                            "reason": "Table talk.",
                        }
                    }
                ),
            )
        return responses_reply(body, "OK.")

    gw = make_gateway(
        official_config("openai:gpt-6-luna"),
        secrets=InMemorySecretsStore({"openai": "test-key"}),
        transport=httpx.MockTransport(reply),
    )
    for purpose in (
        Purpose.gm_prep,
        Purpose.gm_turn,
        Purpose.gm_voice,
        Purpose.seat_turn,
        Purpose.compact,
        Purpose.rule_sandbox,
        Purpose.authoring_chat,
    ):
        current["purpose"] = purpose.value
        await run_metered(gw, purpose, "Hello.", ctx=CallContext())
    current["purpose"] = "channel_judge"
    question = DecisionQuestion(instructions="Intervene?", options={"gm_intervene": "Yes.", "continue_queue": "No."})
    await gw.decide(
        Purpose.channel_judge, DecisionRequest(state={"turn": []}, questions={"floor": question}), ctx=CallContext()
    )

    efforts = {purpose: body.get("reasoning", {}).get("effort") for purpose, body in bodies}
    assert efforts == {
        "gm_prep": "low",
        "gm_turn": "medium",
        "gm_voice": "medium",
        "seat_turn": "none",
        "compact": "none",
        "channel_judge": "none",
        "rule_sandbox": None,
        "authoring_chat": None,
    }


async def test_reasoning_effort_precedence_and_clamping_across_openai_profiles(make_gateway):
    # Precedence: per-purpose > per-model effort > per-model thinking > global effort > global thinking > play defaults.
    models = {
        "openai:gpt-6-luna": ModelConfig(provider="openai", model="gpt-6-luna", thinking=False, reasoning_effort="low"),
        "openai:gpt-6.1-sol": ModelConfig(provider="openai", model="gpt-6.1-sol", thinking=False),
        "openai:o3-mini": ModelConfig(provider="openai", model="o3-mini"),
        "openai:gpt-4.1-mini": ModelConfig(provider="openai", model="gpt-4.1-mini"),
        "openai:gpt-5-search-api": ModelConfig(provider="openai", model="gpt-5-search-api"),
    }
    cfg = official_config(
        models=models,
        thinking=False,
        reasoning_effort="max",
        reasoning_efforts={Purpose.gm_turn: "high", Purpose.seat_turn: "none"},
    )
    gw = make_gateway(cfg, secrets=InMemorySecretsStore({"openai": "test-key"}))
    luna = gw.catalog.require("openai:gpt-6-luna")
    sol = gw.catalog.require("openai:gpt-6.1-sol")
    o3 = gw.catalog.require("openai:o3-mini")
    mini = gw.catalog.require("openai:gpt-4.1-mini")
    search = gw.catalog.require("openai:gpt-5-search-api")

    # Per-purpose beats model effort and model thinking; sol clamps "none" to "low".
    assert gw.reasoning_effort(Purpose.gm_turn, luna) == "high"
    assert gw.reasoning_effort(Purpose.gm_turn, sol) == "high"
    assert gw.reasoning_effort(Purpose.seat_turn, luna) == "none"
    assert gw.reasoning_effort(Purpose.seat_turn, sol) == "low"
    # Model reasoning_effort beats model thinking=False; model thinking=False beats global reasoning_effort="max".
    assert gw.reasoning_effort(Purpose.gm_prep, luna) == "low"
    assert gw.reasoning_effort(Purpose.gm_prep, sol) is None
    # Global reasoning_effort="max" beats global thinking=False and clamps to "high" on o3-mini.
    assert gw.reasoning_effort(Purpose.gm_prep, o3) == "high"
    assert gw.reasoning_effort(Purpose.seat_turn, o3) == "low"
    # Non-reasoning models and models accepting no reasoning efforts always resolve to None.
    assert gw.reasoning_effort(Purpose.gm_turn, mini) is None
    assert gw.reasoning_effort(Purpose.gm_turn, search) is None

    # Wire check: explicit reasoning_effort overrides global thinking=False on Responses, while gpt-4.1-mini omits it.
    sent: list[dict] = []

    def capture(request):
        body = json.loads(request.content)
        sent.append(body)
        return responses_reply(body, "Done.")

    gw_wire = make_gateway(
        official_config(
            models=models,
            thinking=False,
            reasoning_effort="low",
            reasoning_efforts={Purpose.gm_turn: "high"},
        ),
        secrets=InMemorySecretsStore({"openai": "test-key"}),
        transport=httpx.MockTransport(capture),
    )
    await run_metered(gw_wire, Purpose.gm_turn, "Go.", ctx=CallContext(model_override="openai:gpt-6-luna"))
    await run_metered(gw_wire, Purpose.gm_turn, "Go.", ctx=CallContext(model_override="openai:gpt-4.1-mini"))
    assert sent[0]["reasoning"]["effort"] == "high"
    assert "reasoning" not in sent[1]


async def test_compatible_endpoint_receives_only_the_effort_its_model_entry_declares(make_gateway):
    """The entry opts its model in, a purpose may then override it, and nothing else about the request changes."""
    sent: dict[str, dict[str, dict]] = {}

    def handle(request):
        body = json.loads(request.content)
        sent.setdefault(body.pop("model"), {})[body["messages"][-1]["content"]] = body
        return chat_reply({"model": "served"}, {"content": "Hi."})

    cfg = LlmConfig(
        reasoning_effort="max",
        reasoning_efforts={Purpose.seat_turn: "none", Purpose.gm_prep: "high"},
        prompt_cache=True,
        providers={"local": ProviderConfig(kind="openai_compatible", base_url="http://127.0.0.1:8888/v1")},
        models={
            "local:declared": ModelConfig(provider="local", model="declared", thinking=False, reasoning_effort="low"),
            "local:silent": ModelConfig(provider="local", model="silent"),
        },
        slots=ModelDefaults(default="local:declared"),
    )
    gw = make_gateway(cfg, secrets=InMemorySecretsStore({}), transport=httpx.MockTransport(handle))
    efforts = {
        Purpose.gm_turn: "low",
        Purpose.gm_voice: "low",
        Purpose.compact: "low",
        Purpose.gm_prep: "high",
        Purpose.seat_turn: "none",
    }
    for model_id in cfg.models:
        for purpose in efforts:
            ctx = CallContext(game_id="gam_1", seat_id="sea_1", model_override=model_id)
            await run_metered(gw, purpose, purpose.value, ctx=ctx, max_tokens=64, temperature=0.5)

    declared, silent = (gw.catalog.require(model_id) for model_id in cfg.models)
    for purpose, effort in efforts.items():
        assert gw.reasoning_effort(purpose, declared) == effort
        assert gw.reasoning_effort(purpose, silent) is None
        plain = sent["silent"][purpose.value]
        assert "reasoning_effort" not in plain and "thinking" not in plain
        assert sent["declared"][purpose.value] == {**plain, "reasoning_effort": effort}


async def test_compatible_endpoint_receives_the_declared_effort_on_every_tool_round(make_gateway):
    bodies = []

    def handle(request):
        body = json.loads(request.content)
        bodies.append(body)
        if len(bodies) > 1:
            return chat_reply(body, {"content": "Locked."})
        call = {"id": "call-1", "type": "function", "function": {"name": "check_door", "arguments": "{}"}}
        return chat_reply(body, {"content": None, "tool_calls": [call]})

    def check_door() -> str:
        return "The door is locked."

    cfg = LlmConfig(
        providers={"proxy": ProviderConfig(kind="openai_compatible", base_url="https://proxy.example/v1", local=False)},
        models={
            "proxy:gpt-6-luna": ModelConfig(provider="proxy", model="gpt-6-luna", tools=True, reasoning_effort="low")
        },
        slots=ModelDefaults(default="proxy:gpt-6-luna"),
    )
    gw = make_gateway(
        cfg, secrets=InMemorySecretsStore({"proxy": "test-proxy-key"}), transport=httpx.MockTransport(handle)
    )
    async with gw.metered(Purpose.gm_turn, CallContext()) as metering:
        assert "thinking" not in metering.settings
        agent = Agent(metering.model, tools=[check_door])
        result = await agent.run("Check the door.", model_settings=metering.settings)
    assert result.output == "Locked."
    assert [body["reasoning_effort"] for body in bodies] == ["low", "low"]


async def test_reasoning_effort_is_never_forwarded_to_non_openai_providers(make_gateway):
    sent: list[dict] = []

    def handle(request):
        body = json.loads(request.content)
        sent.append(body)
        if request.url.host == "api.anthropic.com":
            return httpx.Response(
                200,
                json={
                    "id": "msg_1",
                    "type": "message",
                    "role": "assistant",
                    "model": body["model"],
                    "content": [{"type": "text", "text": "Hi."}],
                    "stop_reason": "end_turn",
                    "stop_sequence": None,
                    "usage": {"input_tokens": 10, "output_tokens": 2},
                },
            )
        return chat_reply(body, {"content": "Hi."})

    cfg = LlmConfig(
        reasoning_effort="low",
        reasoning_efforts={Purpose.gm_prep: "low", Purpose.gm_turn: "medium"},
        providers={
            "anthropic": ProviderConfig(kind="anthropic"),
            "proxy": ProviderConfig(kind="openai_compatible", base_url="https://proxy.example/v1", local=False),
        },
        models={
            "anthropic:claude-sonnet-5-5": ModelConfig(provider="anthropic", model="claude-sonnet-5-5"),
            "proxy:gpt-6-luna": ModelConfig(provider="proxy", model="gpt-6-luna", tools=True),
        },
        slots=ModelDefaults(default="anthropic:claude-sonnet-5-5"),
    )
    gw = make_gateway(
        cfg,
        secrets=InMemorySecretsStore({"anthropic": "sk-ant-test", "proxy": "sk-proxy-test"}),
        transport=httpx.MockTransport(handle),
    )
    await run_metered(
        gw, Purpose.gm_prep, "Prep.", ctx=CallContext(model_override="anthropic:claude-sonnet-5-5"), max_tokens=64
    )
    await run_metered(gw, Purpose.gm_turn, "Turn.", ctx=CallContext(model_override="proxy:gpt-6-luna"))
    assert len(sent) == 2
    for body in sent:
        assert "reasoning" not in body and "reasoning_effort" not in body and "openai_reasoning_effort" not in body
    assert sent[0].get("thinking") is None
