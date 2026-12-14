"""Provider adapters using mock HTTP transports."""

from __future__ import annotations

import json

import httpx
import pytest
from tests.support.metered import run_metered
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_llm._pai import MeteredModel, prompt_cache_key
from fireside_models.ids import new_game_id, new_seat_id
from fireside_models.llm import CallContext, Purpose
from fireside_llm.secrets import InMemorySecretsStore
from fireside_llm.config import LlmConfig, ModelConfig, ModelDefaults, ProviderConfig, RetryConfig
from pydantic import BaseModel

from tests.support.openai_responses import responses_reply

INSTRUCTIONS = "You are the narrator."
PROMPT = "Describe the tavern."
CTX = CallContext(game_id="gam_1", job_id="job_1")


def anthropic_config(
    model: str = "anthropic:claude-sonnet-5-5", *, prompt_cache: bool = False, retry: RetryConfig | None = None
) -> LlmConfig:
    return LlmConfig(
        model=model,
        prompt_cache=prompt_cache,
        providers={"anthropic": ProviderConfig(kind="anthropic")},
        models={model: ModelConfig(provider="anthropic", model=model.partition(":")[2])},
        slots=ModelDefaults(default=model),
        retry=retry or RetryConfig(),
    )


def openai_config(model: str = "openai:gpt-4.1-mini", *, prompt_cache: bool = False) -> LlmConfig:
    return LlmConfig(
        model=model,
        prompt_cache=prompt_cache,
        providers={"openai": ProviderConfig(kind="openai")},
        models={model: ModelConfig(provider="openai", model=model.partition(":")[2])},
        slots=ModelDefaults(default=model),
    )


def compatible_config(name: str, base_url: str, *models: str, retry: RetryConfig | None = None) -> LlmConfig:
    entries = {f"{name}:{model}": ModelConfig(provider=name, model=model) for model in models}
    return LlmConfig(
        providers={name: ProviderConfig(kind="openai_compatible", base_url=base_url)},
        models=entries,
        slots=ModelDefaults(default=next(iter(entries))),
        retry=retry or RetryConfig(),
    )


def anthropic_message(model: str, content: list, usage: dict, stop: str = "end_turn") -> dict:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": usage,
    }


def anthropic_reply(req: httpx.Request, message: dict) -> httpx.Response:
    """Return SSE when Anthropic SDK auto-streams large default max_tokens, otherwise JSON."""
    body = json.loads(req.content)
    if not body.get("stream"):
        return httpx.Response(200, json=message)
    usage = message["usage"]
    events: list[tuple[str, dict]] = [
        (
            "message_start",
            {
                "type": "message_start",
                "message": {**message, "content": [], "stop_reason": None, "usage": {**usage, "output_tokens": 0}},
            },
        )
    ]
    for index, block in enumerate(message["content"]):
        if block["type"] == "text":
            events.append(
                (
                    "content_block_start",
                    {"type": "content_block_start", "index": index, "content_block": {"type": "text", "text": ""}},
                )
            )
            events.append(
                (
                    "content_block_delta",
                    {
                        "type": "content_block_delta",
                        "index": index,
                        "delta": {"type": "text_delta", "text": block["text"]},
                    },
                )
            )
            events.append(("content_block_stop", {"type": "content_block_stop", "index": index}))
        elif block["type"] == "tool_use":
            events.append(
                (
                    "content_block_start",
                    {
                        "type": "content_block_start",
                        "index": index,
                        "content_block": {"type": "tool_use", "id": block["id"], "name": block["name"], "input": {}},
                    },
                )
            )
            events.append(
                (
                    "content_block_delta",
                    {
                        "type": "content_block_delta",
                        "index": index,
                        "delta": {"type": "input_json_delta", "partial_json": json.dumps(block["input"])},
                    },
                )
            )
            events.append(("content_block_stop", {"type": "content_block_stop", "index": index}))
    events.append(
        (
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": message["stop_reason"], "stop_sequence": None},
                "usage": {"output_tokens": usage["output_tokens"]},
            },
        )
    )
    events.append(("message_stop", {"type": "message_stop"}))
    sse = "".join(f"event: {name}\ndata: {json.dumps(payload)}\n\n" for name, payload in events)
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=sse)


def openai_completion(model: str, content: str, prompt_tokens: int, completion_tokens: int) -> dict:
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 1700000000,
        "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    }


def system_text(body: dict) -> str:
    sysv = body.get("system")
    if isinstance(sysv, list):
        return "".join(b.get("text", "") for b in sysv)
    return sysv or ""


class Out(BaseModel):
    speech: str


def anthropic_server(calls: list):
    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        authed = (
            req.headers.get("x-api-key") == "sk-ant-secret-123456"
            or req.headers.get("authorization") == "Bearer sk-ant-secret-123456"
        )
        if not authed:
            return httpx.Response(401, json={"error": {"message": "invalid x-api-key"}})
        if req.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "claude-sonnet-4-5"}]})
        body = json.loads(req.content)
        if "tools" in body:
            return anthropic_reply(
                req,
                anthropic_message(
                    body["model"],
                    [
                        {
                            "type": "tool_use",
                            "id": "toolu_1",
                            "name": body["tools"][0]["name"],
                            "input": {"speech": "Hello"},
                        }
                    ],
                    {"input_tokens": 100, "output_tokens": 20},
                    stop="tool_use",
                ),
            )
        return anthropic_reply(
            req,
            anthropic_message(
                body["model"],
                [{"type": "text", "text": "The fog is thick."}],
                {"input_tokens": 50, "output_tokens": 10},
            ),
        )

    return httpx.MockTransport(handler)


async def test_anthropic_ping_and_call(env, make_gateway, usage_rows):
    calls: list = []
    secrets = InMemorySecretsStore({"anthropic": "sk-ant-secret-123456"})
    gw = make_gateway(anthropic_config(), secrets=secrets, transport=anthropic_server(calls))
    av = gw.adapters("anthropic").ping()
    assert av.ok
    text, usage = await run_metered(gw, Purpose.gm_turn, PROMPT, instructions=INSTRUCTIONS, ctx=CTX)
    assert text == "The fog is thick." and usage.model == "anthropic:claude-sonnet-5-5"
    assert usage.cost_usd_micros == 50 * 2 + 10 * 10  # 2$/10$ per 1M
    body = json.loads(calls[-1].content)
    assert system_text(body) == "You are the narrator." and body["model"] == "claude-sonnet-5-5"
    assert body.get("thinking") is None
    assert "cache_control" not in json.dumps(body)
    out, _ = await run_metered(gw, Purpose.seat_turn, PROMPT, instructions=INSTRUCTIONS, ctx=CTX, output_model=Out)
    assert out == Out(speech="Hello")
    assert (await usage_rows(env))[0].provider == "anthropic"


async def test_missing_key_unavailable(make_gateway):
    config = anthropic_config()
    config.model = None
    config.slots.default = ""
    gw = make_gateway(config, secrets=InMemorySecretsStore(), transport=anthropic_server([]))
    with pytest.raises(DomainError) as ei:
        await run_metered(gw, Purpose.gm_turn, PROMPT, instructions=INSTRUCTIONS, ctx=CTX)
    assert ei.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE and ei.value.details["reason"] == "no_default_model"
    gw.router.set_defaults(ModelDefaults(default="anthropic:claude-sonnet-5-5"))
    with pytest.raises(DomainError) as ei:
        await run_metered(gw, Purpose.gm_turn, PROMPT, instructions=INSTRUCTIONS, ctx=CTX)
    assert ei.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE and ei.value.details["reason"] == "missing_key"
    av = gw.adapters("anthropic").ping()
    assert not av.ok and av.detail == "missing_key"


async def test_openai_json_schema(make_gateway):
    seen: list = []

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/v1/responses"
        body = json.loads(req.content)
        seen.append(body)
        return responses_reply(body, '{"speech": "OK"}')

    gw = make_gateway(
        openai_config(),
        secrets=InMemorySecretsStore({"openai": "sk-openai-abcdefgh"}),
        transport=httpx.MockTransport(handler),
    )
    out, usage = await run_metered(gw, Purpose.seat_turn, PROMPT, instructions=INSTRUCTIONS, ctx=CTX, output_model=Out)
    assert out.speech == "OK" and usage.tokens_in == 120
    assert seen[0]["text"]["format"]["type"] == "json_schema"
    # Provider defaults first: omit the output limit, the reasoning effort and prompt_cache_key by default.
    assert "max_output_tokens" not in seen[0] and "reasoning" not in seen[0]
    assert "prompt_cache_key" not in seen[0]


def compat_server(state: dict):
    def handler(req: httpx.Request) -> httpx.Response:
        if state.get("down"):
            raise httpx.ConnectError("connection refused", request=req)
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "qwen2.5:7b"}, {"id": "llama3:8b"}]})
        body = json.loads(req.content)
        state.setdefault("bodies", []).append(body)
        return httpx.Response(200, json=openai_completion(body["model"], '{"speech": "Local reply"}', 7, 2))

    return httpx.MockTransport(handler)


async def test_openai_compatible_explicit_models_and_offline(env, make_gateway, usage_rows):
    state: dict = {}
    cfg = compatible_config("ollama", "http://local/v1", "qwen2.5:7b", "llama3:8b", retry=RetryConfig(jitter=0))
    gw = make_gateway(cfg, transport=compat_server(state))
    await gw.catalog.refresh_availability()
    local = {s.id: s for s in gw.catalog.specs() if s.local}
    assert set(local) == {"ollama:qwen2.5:7b", "ollama:llama3:8b"}
    assert all(s.price_in == 0 and s.local for s in local.values())
    out, usage = await run_metered(
        gw, Purpose.rule_sandbox, PROMPT, instructions=INSTRUCTIONS, ctx=CTX, output_model=Out
    )
    assert out.speech == "Local reply" and usage.cost_usd_micros == 0 and usage.model == "ollama:qwen2.5:7b"
    sent = json.dumps(state["bodies"][0]["messages"], ensure_ascii=False)
    assert "speech" in sent and "schema" in sent.lower()
    assert state["bodies"][0].get("response_format", {}).get("type") != "json_schema"
    assert "tools" not in state["bodies"][0]
    state["down"] = True
    with pytest.raises(DomainError) as ei:
        await run_metered(gw, Purpose.rule_sandbox, PROMPT, instructions=INSTRUCTIONS, ctx=CTX)
    assert ei.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE
    assert ei.value.details["reason"] == "unreachable" and ei.value.details["provider"] == "openai_compatible:ollama"
    await gw.catalog.refresh_availability()
    with pytest.raises(DomainError) as ei2:
        gw.resolve_model(Purpose.rule_sandbox, CallContext(model_override="ollama:llama3:8b"))
    assert ei2.value.details["reason"] == "unreachable"
    assert (await usage_rows(env))[0].outcome == "failed"


async def test_429_backoff_then_rejected(env, make_gateway, usage_rows):
    hits: list = []

    def handler(req: httpx.Request) -> httpx.Response:
        hits.append(req)
        return httpx.Response(429, json={"error": {"message": "rate limited"}})

    sleeps: list[float] = []
    gw = make_gateway(
        anthropic_config(retry=RetryConfig(jitter=0)),
        secrets=InMemorySecretsStore({"anthropic": "sk-ant-x-1234567"}),
        transport=httpx.MockTransport(handler),
        sleep=lambda s: (sleeps.append(s), env.clock.tick(s)),
    )
    t0 = env.clock.now()
    with pytest.raises(DomainError) as ei:
        await run_metered(gw, Purpose.gm_turn, PROMPT, instructions=INSTRUCTIONS, ctx=CTX)
    assert ei.value.code == ErrorCode.E_PROVIDER_REJECTED and ei.value.details["status"] == 429
    assert len(hits) == 4 and sleeps == [1.0, 2.0, 4.0]
    assert (env.clock.now() - t0).total_seconds() == 7.0
    assert (await usage_rows(env))[0].outcome == "failed"


async def test_backoff_releases_concurrency_slot(env, make_gateway):
    n = {"i": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        n["i"] += 1
        if n["i"] == 1:
            return httpx.Response(429, json={"error": {"message": "rate limited"}})
        return anthropic_reply(
            req, anthropic_message("m", [{"type": "text", "text": "ok"}], {"input_tokens": 1, "output_tokens": 1})
        )

    slot_free: list[bool] = []
    gw = make_gateway(
        anthropic_config(retry=RetryConfig(jitter=0)),
        secrets=InMemorySecretsStore({"anthropic": "sk-ant-x-1234567"}),
        transport=httpx.MockTransport(handler),
        sleep=lambda s: slot_free.append(not gw.limiter._sem("anthropic").locked()),
    )
    gw.limiter.set_limit("anthropic", 1)
    text, _ = await run_metered(gw, Purpose.gm_turn, PROMPT, instructions=INSTRUCTIONS, ctx=CTX)
    assert text == "ok"
    assert slot_free == [True]


async def test_http_timeout_leaves_room_to_retry(env, make_gateway, usage_rows):
    hits: list = []

    def handler(req: httpx.Request) -> httpx.Response:
        hits.append(req)
        if len(hits) == 1:
            raise httpx.ReadTimeout("simulated read timeout")
        return anthropic_reply(
            req, anthropic_message("m", [{"type": "text", "text": "ok"}], {"input_tokens": 1, "output_tokens": 1})
        )

    sleeps: list[float] = []
    gw = make_gateway(
        anthropic_config(retry=RetryConfig(jitter=0)),
        secrets=InMemorySecretsStore({"anthropic": "sk-ant-x-1234567"}),
        transport=httpx.MockTransport(handler),
        sleep=lambda s: (sleeps.append(s), env.clock.tick(s)),
    )
    text, _ = await run_metered(gw, Purpose.gm_turn, PROMPT, instructions=INSTRUCTIONS, ctx=CTX, timeout_s=0.5)
    assert text == "ok" and len(hits) == 2 and sleeps == [1.0]
    assert (await usage_rows(env))[0].outcome == "ok"


async def test_compatible_endpoint_does_not_send_env_org_headers(env, make_gateway, monkeypatch):
    monkeypatch.setenv("OPENAI_ORG_ID", "org-secret-123")
    monkeypatch.setenv("OPENAI_PROJECT_ID", "proj-secret-456")
    seen: list = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.headers)
        body = json.loads(req.content)
        return httpx.Response(200, json=openai_completion(body["model"], '{"speech": "Reply"}', 7, 2))

    cfg = compatible_config("thirdparty", "https://thirdparty.example/v1", "m1", retry=RetryConfig(jitter=0))
    gw = make_gateway(cfg, transport=httpx.MockTransport(handler))
    ctx = CallContext(game_id="gam_1", job_id="job_1", model_override="thirdparty:m1")
    await run_metered(gw, Purpose.rule_sandbox, PROMPT, instructions=INSTRUCTIONS, ctx=ctx, output_model=Out)
    assert seen
    for headers in seen:
        assert "openai-organization" not in headers and "openai-project" not in headers
        assert "authorization" not in headers


async def test_compatible_endpoint_without_key_omits_authorization_and_surfaces_provider_auth_error(
    make_gateway, monkeypatch
):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env-must-not-leak")
    seen_headers: list[dict[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen_headers.append(dict(req.headers))
        return httpx.Response(401, json={"error": {"message": "missing authentication"}})

    cfg = compatible_config("remote", "https://remote.example/v1", "m1", retry=RetryConfig(jitter=0))
    gw = make_gateway(cfg, transport=httpx.MockTransport(handler))
    ctx = CallContext(game_id="gam_1", model_override="remote:m1")
    with pytest.raises(DomainError) as caught:
        await run_metered(gw, Purpose.gm_turn, PROMPT, instructions=INSTRUCTIONS, ctx=ctx)
    assert caught.value.code == ErrorCode.E_PROVIDER_REJECTED and caught.value.details["status"] == 401
    assert seen_headers and "authorization" not in seen_headers[0]


async def test_retry_after_honored_and_capped(make_gateway):
    n = {"i": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        n["i"] += 1
        if n["i"] == 1:
            return httpx.Response(429, headers={"retry-after": "7"}, json={})
        if n["i"] == 2:
            return httpx.Response(503, headers={"retry-after": "999"}, json={})
        return anthropic_reply(
            req, anthropic_message("m", [{"type": "text", "text": "ok"}], {"input_tokens": 1, "output_tokens": 1})
        )

    sleeps: list[float] = []
    gw = make_gateway(
        anthropic_config(retry=RetryConfig(max_retry_after_s=30.0)),
        secrets=InMemorySecretsStore({"anthropic": "sk-ant-x-1234567"}),
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
    )
    text, _ = await run_metered(gw, Purpose.gm_turn, PROMPT, instructions=INSTRUCTIONS, ctx=CTX)
    assert text == "ok" and sleeps == [7.0, 30.0]


async def test_rejected_no_retry_and_redacted(make_gateway):
    key = "sk-ant-leaky-key-998877"

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": f"bad request for key {key}"}})

    sleeps: list[float] = []
    gw = make_gateway(
        anthropic_config(),
        secrets=InMemorySecretsStore({"anthropic": key}),
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
    )
    with pytest.raises(DomainError) as ei:
        await run_metered(gw, Purpose.gm_turn, PROMPT, instructions=INSTRUCTIONS, ctx=CTX)
    assert ei.value.code == ErrorCode.E_PROVIDER_REJECTED and not sleeps
    assert key not in json.dumps(ei.value.details, ensure_ascii=False)


def test_flatten_v2_71_parts():
    from dataclasses import dataclass

    from pydantic_ai.messages import (
        CompactionPart,
        InstructionCapabilityPart,
        ModelRequest,
        OperatorSource,
        OperatorText,
        RetryFeedbackPart,
        RetryInfo,
        ToolReturnPart,
    )

    from fireside_llm._pai import flatten

    @dataclass(repr=False, kw_only=True)
    class NotePart(InstructionCapabilityPart, namespace="test"):
        pass

    msg = ModelRequest(
        parts=[
            CompactionPart(content="Story so far"),
            RetryFeedbackPart(content="Supply the missing field.", retry=RetryInfo(cause="model_retry")),
            ToolReturnPart(tool_name="recall", content="Invalid arguments", outcome="retried"),
            NotePart(content=OperatorText("One step remains."), source=OperatorSource()),
        ]
    )
    texts = [m.content for m in flatten([msg])]
    assert any("[summary] Story so far" in t for t in texts)
    assert any("[retry]" in t and "Supply the missing field." in t for t in texts)
    assert any("[retry:recall]" in t and "Invalid arguments" in t for t in texts)
    assert any("One step remains." in t for t in texts)


def test_a_prompts_own_cache_point_marks_its_run_and_adds_no_text():
    from pydantic_ai.messages import (
        CachePoint,
        ModelRequest,
        ModelResponse,
        TextPart,
        ToolCallPart,
        ToolReturnPart,
        UserPromptPart,
    )

    from fireside_llm._pai import _marks_cache_point, _without_cache_points, flatten

    marked = ModelRequest(parts=[UserPromptPart(content=["Your turn.", CachePoint(), "My note."])])
    call = ModelResponse(parts=[ToolCallPart("write_note", {"markdown": "New."}, tool_call_id="call_1")])
    returned = ModelRequest(parts=[ToolReturnPart("write_note", "Notebook saved.", tool_call_id="call_1")])
    later = ModelRequest(parts=[UserPromptPart(content="Next turn.")])
    assert _marks_cache_point([marked])
    # The requests that follow a tool call within the run still belong to the prompt that started it.
    assert _marks_cache_point([marked, call, returned])
    # A later run's own prompt decides for that run, and a prompt without a cache point marks nothing.
    assert not _marks_cache_point([marked, call, returned, ModelResponse(parts=[TextPart("Aye.")]), later])
    assert not _marks_cache_point([later]) and not _marks_cache_point([])
    # Leaving the cache points out keeps the text in order and every other message as it was.
    stripped = _without_cache_points([marked, call, returned, later])
    assert isinstance(stripped[0], ModelRequest) and [p.content for p in stripped[0].parts] == [
        ["Your turn.", "My note."]
    ]
    assert stripped[1:] == [call, returned, later] and stripped[3] is later
    # A model reads the prompt's parts a blank line apart; the cache point adds no text.
    assert [m.content for m in flatten([marked])] == ["Your turn.\n\nMy note."]


async def test_anthropic_caches_static_instructions_tools_and_table_history_only_when_configured(make_gateway):
    calls = []
    gateway = make_gateway(
        anthropic_config(prompt_cache=True),
        secrets=InMemorySecretsStore({"anthropic": "sk-ant-secret-123456"}),
        transport=anthropic_server(calls),
    )
    _, usage = await run_metered(
        gateway,
        Purpose.gm_turn,
        PROMPT,
        instructions=INSTRUCTIONS,
        ctx=CallContext(game_id="gam_one", seat_id="seat_one", model_override="openai:gpt-4.1-mini"),
        output_model=Out,
    )
    assert usage.model == "anthropic:claude-sonnet-5-5"
    body = json.loads(calls[-1].content)
    assert body["system"][-1]["cache_control"]["type"] == "ephemeral"
    assert body["tools"][-1]["cache_control"]["type"] == "ephemeral"
    assert body["messages"][-1]["content"][-1]["cache_control"]["type"] == "ephemeral"


@pytest.mark.parametrize("streaming", [False, True])
async def test_openai_transmits_seat_cache_key_only_when_prompt_cache_is_configured(make_gateway, streaming):
    from pydantic_ai.messages import ModelRequest, UserPromptPart
    from pydantic_ai.models import ModelRequestParameters

    bodies = []

    def respond(req):
        assert req.url.path == "/v1/responses"
        body = json.loads(req.content)
        bodies.append(body)
        return responses_reply(body, "Yes")

    # Default config omits prompt_cache_key.
    default_gw = make_gateway(
        openai_config(),
        secrets=InMemorySecretsStore({"openai": "test-key"}),
        transport=httpx.MockTransport(respond),
    )
    async with default_gw.metered("gm_turn", CallContext(game_id="gam_table", seat_id="seat_one")) as meter:
        messages = [ModelRequest(parts=[UserPromptPart(content="Open the door")])]
        if streaming:
            async with meter.model.request_stream(messages, meter.settings, ModelRequestParameters()) as response:
                async for _ in response:
                    pass
        else:
            await meter.model.request(messages, meter.settings, ModelRequestParameters())
    assert "prompt_cache_key" not in bodies.pop()

    # Explicitly enabling prompt_cache forwards the hashed per-seat/purpose key.
    gateway = make_gateway(
        openai_config(prompt_cache=True),
        secrets=InMemorySecretsStore({"openai": "test-key"}),
        transport=httpx.MockTransport(respond),
    )
    for seat in ("seat_one", "seat_one", "seat_two"):
        async with gateway.metered("gm_turn", CallContext(game_id="gam_table", seat_id=seat)) as meter:
            messages = [ModelRequest(parts=[UserPromptPart(content="Open the door")])]
            if streaming:
                async with meter.model.request_stream(messages, meter.settings, ModelRequestParameters()) as response:
                    async for _ in response:
                        pass
            else:
                await meter.model.request(messages, meter.settings, ModelRequestParameters())
    one, again, two = (body["prompt_cache_key"] for body in bodies)
    assert one == again == prompt_cache_key(CallContext(game_id="gam_table", seat_id="seat_one"), Purpose.gm_turn)
    assert two == prompt_cache_key(CallContext(game_id="gam_table", seat_id="seat_two"), Purpose.gm_turn) != one


@pytest.mark.parametrize("provider", ["anthropic", "openai"])
async def test_a_voice_fork_sends_the_gm_beats_tools_and_cache_identity_with_tool_calls_switched_off(
    make_gateway, provider
):
    from pydantic_ai.messages import ModelRequest, UserPromptPart
    from pydantic_ai.models import ModelRequestParameters
    from pydantic_ai.tools import ToolDefinition

    bodies: list[dict] = []

    def respond(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        bodies.append(body)
        if provider == "openai":
            return responses_reply(body, "<speech>Hm.</speech>")
        reply = [{"type": "text", "text": "<speech>Hm.</speech>"}]
        return anthropic_reply(req, anthropic_message(body["model"], reply, {"input_tokens": 30, "output_tokens": 1}))

    model = {"anthropic": "anthropic:claude-sonnet-5-5", "openai": "openai:gpt-4.1-mini"}[provider]
    gateway = make_gateway(
        anthropic_config(model=model, prompt_cache=True)
        if provider == "anthropic"
        else openai_config(model=model, prompt_cache=True),
        secrets=InMemorySecretsStore({provider: "sk-ant-secret-123456"}),
        transport=httpx.MockTransport(respond),
    )
    ctx = CallContext(game_id="gam_table", seat_id="seat_gm")
    schema = {"type": "object", "properties": {"kind": {"type": "string"}}, "required": ["kind"]}
    tools = [ToolDefinition(name="handoff", description="Hand the floor over.", parameters_json_schema=schema)]
    history = [ModelRequest(parts=[UserPromptPart(content="The bell tolls.")], instructions="You are the GM.")]
    for purpose, choice in ((Purpose.gm_turn, None), (Purpose.gm_voice, "none")):
        async with gateway.metered(purpose, ctx) as meter:
            settings = dict(meter.settings or {})
            if choice:
                settings["tool_choice"] = choice
            await meter.model.request(history, settings, ModelRequestParameters(function_tools=tools))
    beat, voice = bodies
    # The fork advertises the very same tools under the same system prompt and history; only the choice differs.
    assert voice["tools"] == beat["tools"] and [t["name"] for t in voice["tools"]] == ["handoff"]
    history = "input" if provider == "openai" else "messages"
    assert voice[history] == beat[history]
    assert voice.get("system") == beat.get("system") and voice.get("instructions") == beat.get("instructions")
    if provider == "openai":
        assert (beat.get("tool_choice"), voice["tool_choice"]) == ("auto", "none")
        assert voice["prompt_cache_key"] == beat["prompt_cache_key"] == prompt_cache_key(ctx, Purpose.gm_turn)
    else:
        assert (beat.get("tool_choice"), voice["tool_choice"]) == ({"type": "auto"}, {"type": "none"})


async def test_each_purpose_of_a_seat_has_its_own_openai_cache_key_within_the_length_limit(make_gateway):
    gateway = make_gateway(openai_config(prompt_cache=True), secrets=InMemorySecretsStore({"openai": "test-key"}))
    # Real identifiers: a game ID and a seat ID together already take 62 of the 64 characters OpenAI accepts.
    ctx = CallContext(game_id=new_game_id(), seat_id=new_seat_id())
    assert len(f"{ctx.game_id}:{ctx.seat_id}") == 62
    keys: dict[Purpose, str] = {}
    for purpose in (Purpose.gm_turn, Purpose.gm_prep, Purpose.seat_turn, Purpose.compact, Purpose.gm_turn):
        async with gateway.metered(purpose, ctx) as meter:
            assert isinstance(meter.model, MeteredModel)
            key = meter.model._request_settings(None)["openai_prompt_cache_key"]
        assert keys.setdefault(purpose, key) == key
        assert 0 < len(key) <= 64
    assert len(set(keys.values())) == 4
    other_seat = ctx.model_copy(update={"seat_id": new_seat_id()})
    assert prompt_cache_key(other_seat, Purpose.gm_turn) not in keys.values()
    # A voiced line forks the GM's own session, so it reads the front-stage GM's cache under the same key.
    async with gateway.metered(Purpose.gm_voice, ctx) as meter:
        assert isinstance(meter.model, MeteredModel)
        assert meter.model._request_settings(None)["openai_prompt_cache_key"] == keys[Purpose.gm_turn]
    assert prompt_cache_key(ctx, Purpose.gm_voice) == keys[Purpose.gm_turn]
    assert prompt_cache_key(other_seat, Purpose.gm_voice) != keys[Purpose.gm_turn]
