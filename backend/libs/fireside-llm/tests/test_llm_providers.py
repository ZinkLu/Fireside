"""AC-LLM-01/05/08：假 HTTP 服务器（httpx.MockTransport）上的提供方适配器。"""

from __future__ import annotations

import json

import httpx
import pytest
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_llm import CallContext, InMemorySecretsStore, LlmConfig, Message, Purpose
from fireside_llm.config import CompatibleEndpoint, ModelDefaults, ProvidersConfig, RetryConfig
from pydantic import BaseModel

MSGS = [Message("system", "你是旁白。"), Message("user", "描述酒馆。")]
CTX = CallContext(channel_id="chn_1", run_id="run_1")


@pytest.fixture
def catalog_anthropic_deprecation():
    # These mocked calls intentionally exercise the pinned catalog model.
    # Assert its SDK warning; unrelated warnings still fail strict test runs.
    with pytest.warns(DeprecationWarning, match="^The model 'claude-sonnet-4-5' is deprecated"):
        yield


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
        if req.headers.get("x-api-key") != "sk-ant-secret-123456":
            return httpx.Response(401, json={"error": {"message": "invalid x-api-key"}})
        if req.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "claude-sonnet-4-5"}]})
        body = json.loads(req.content)
        if "tools" in body:
            return httpx.Response(
                200,
                json=anthropic_message(
                    body["model"],
                    [
                        {
                            "type": "tool_use",
                            "id": "toolu_1",
                            "name": body["tools"][0]["name"],
                            "input": {"speech": "你好"},
                        }
                    ],
                    {"input_tokens": 100, "output_tokens": 20},
                    stop="tool_use",
                ),
            )
        return httpx.Response(
            200,
            json=anthropic_message(
                body["model"], [{"type": "text", "text": "雾很大。"}], {"input_tokens": 50, "output_tokens": 10}
            ),
        )

    return httpx.MockTransport(handler)


async def test_anthropic_ping_and_call(env, make_gateway, usage_rows, catalog_anthropic_deprecation):  # AC-LLM-01
    calls: list = []
    secrets = InMemorySecretsStore({"anthropic": "sk-ant-secret-123456"})
    gw = make_gateway(LlmConfig(), secrets=secrets, transport=anthropic_server(calls))
    av = await gw.settings.test("anthropic")
    assert av.ok
    text, usage = await gw.call(Purpose.narrator, MSGS, ctx=CTX)
    assert text == "雾很大。" and usage.model == "anthropic:claude-sonnet-4-5"
    assert usage.cost_usd_micros == 50 * 3 + 10 * 15  # 3$/15$ per 1M
    body = json.loads(calls[-1].content)
    assert system_text(body) == "你是旁白。" and body["model"] == "claude-sonnet-4-5"
    assert "thinking" not in body  # thinking 一律关闭（D-055）
    out, _ = await gw.call(Purpose.actor_turn, MSGS, ctx=CTX, output_schema=Out)
    assert out == Out(speech="你好")
    assert (await usage_rows(env))[0].provider == "anthropic"


async def test_missing_key_unavailable(make_gateway):  # AC-LLM-01
    gw = make_gateway(LlmConfig(), secrets=InMemorySecretsStore(), transport=anthropic_server([]))
    # 没选模型、也没有任何钥匙：自动挑不出来
    with pytest.raises(DomainError) as ei:
        await gw.call(Purpose.narrator, MSGS, ctx=CTX)
    assert ei.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE and ei.value.details["reason"] == "no_default_model"
    # 选了模型，但它的提供方没有钥匙
    gw.router.set_defaults(ModelDefaults(default="anthropic:claude-sonnet-4-5"))
    with pytest.raises(DomainError) as ei:
        await gw.call(Purpose.narrator, MSGS, ctx=CTX)
    assert ei.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE and ei.value.details["reason"] == "missing_key"
    av = await gw.settings.test("anthropic")
    assert not av.ok and av.detail == "missing_key"


async def test_openai_json_schema(make_gateway):
    seen: list = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        seen.append(body)
        return httpx.Response(200, json=openai_completion(body["model"], '{"speech": "好"}', 10, 3))

    gw = make_gateway(
        LlmConfig(),
        secrets=InMemorySecretsStore({"openai": "sk-openai-abcdefgh"}),
        transport=httpx.MockTransport(handler),
    )
    gw.router.set_defaults(ModelDefaults(default="openai:gpt-4.1-mini"))
    out, usage = await gw.call(Purpose.actor_turn, MSGS, ctx=CTX, output_schema=Out)
    assert out.speech == "好" and usage.tokens_in == 10
    assert seen[0]["response_format"]["type"] == "json_schema"


def compat_server(state: dict):
    def handler(req: httpx.Request) -> httpx.Response:
        if state.get("down"):
            raise httpx.ConnectError("connection refused", request=req)
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "qwen2.5:7b"}, {"id": "llama3:8b"}]})
        body = json.loads(req.content)
        state.setdefault("bodies", []).append(body)
        return httpx.Response(200, json=openai_completion(body["model"], '{"speech": "本地回答"}', 7, 2))

    return httpx.MockTransport(handler)


async def test_openai_compatible_discovery_and_offline(env, make_gateway, usage_rows):  # AC-LLM-05
    state: dict = {}
    cfg = LlmConfig(
        providers=ProvidersConfig(compatible=[CompatibleEndpoint(name="ollama", base_url="http://local/v1")]),
        retry=RetryConfig(jitter=0),
    )
    gw = make_gateway(cfg, transport=compat_server(state))
    await gw.catalog.refresh_availability()
    gw.router.set_defaults(ModelDefaults(default="ollama:qwen2.5:7b"))
    local = {s.id: s for s in gw.catalog.local_specs()}
    assert set(local) == {"ollama:qwen2.5:7b", "ollama:llama3:8b"}
    assert all(s.tier == "local" and s.price_in == 0 and s.local for s in local.values())
    out, usage = await gw.call(Purpose.distill, MSGS, ctx=CTX, output_schema=Out)
    assert out.speech == "本地回答" and usage.cost_usd_micros == 0 and usage.model == "ollama:qwen2.5:7b"
    # 无 json_schema / tools 能力 → schema 写进提示词，后校验（PromptedOutput）
    sent = json.dumps(state["bodies"][0]["messages"], ensure_ascii=False)
    assert "speech" in sent and "schema" in sent.lower()
    assert state["bodies"][0].get("response_format", {}).get("type") != "json_schema"
    assert "tools" not in state["bodies"][0]
    # 服务器关闭 → 重试后 E_PROVIDER_UNAVAILABLE(unreachable)
    state["down"] = True
    with pytest.raises(DomainError) as ei:
        await gw.call(Purpose.distill, MSGS, ctx=CTX)
    assert ei.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE
    assert ei.value.details["reason"] == "unreachable" and ei.value.details["provider"] == "openai_compatible:ollama"
    # 可用性刷新后：路由也判不可用
    await gw.catalog.refresh_availability()
    with pytest.raises(DomainError) as ei2:
        gw.resolve_model(Purpose.summary, CallContext(model_override="ollama:llama3:8b"))
    assert ei2.value.details["reason"] == "unreachable"
    assert (await usage_rows(env))[0].outcome == "failed"


async def test_429_backoff_then_rejected(env, make_gateway, usage_rows, catalog_anthropic_deprecation):  # AC-LLM-08
    hits: list = []

    def handler(req: httpx.Request) -> httpx.Response:
        hits.append(req)
        return httpx.Response(429, json={"error": {"message": "rate limited"}})

    sleeps: list[float] = []
    gw = make_gateway(
        LlmConfig(retry=RetryConfig(jitter=0)),
        secrets=InMemorySecretsStore({"anthropic": "sk-ant-x-1234567"}),
        transport=httpx.MockTransport(handler),
        sleep=lambda s: (sleeps.append(s), env.clock.tick(s)),
    )
    t0 = env.clock.now()
    with pytest.raises(DomainError) as ei:
        await gw.call(Purpose.narrator, MSGS, ctx=CTX)
    assert ei.value.code == ErrorCode.E_PROVIDER_REJECTED and ei.value.details["status"] == 429
    assert len(hits) == 4 and sleeps == [1.0, 2.0, 4.0]
    assert (env.clock.now() - t0).total_seconds() == 7.0
    assert (await usage_rows(env))[0].outcome == "failed"


async def test_retry_after_honored_and_capped(make_gateway, catalog_anthropic_deprecation):
    n = {"i": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        n["i"] += 1
        if n["i"] == 1:
            return httpx.Response(429, headers={"retry-after": "7"}, json={})
        if n["i"] == 2:
            return httpx.Response(503, headers={"retry-after": "999"}, json={})
        return httpx.Response(
            200, json=anthropic_message("m", [{"type": "text", "text": "ok"}], {"input_tokens": 1, "output_tokens": 1})
        )

    sleeps: list[float] = []
    gw = make_gateway(
        LlmConfig(),
        secrets=InMemorySecretsStore({"anthropic": "sk-ant-x-1234567"}),
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
    )
    text, _ = await gw.call(Purpose.narrator, MSGS, ctx=CTX)
    assert text == "ok" and sleeps == [7.0, 30.0]


async def test_rejected_no_retry_and_redacted(make_gateway, catalog_anthropic_deprecation):
    key = "sk-ant-leaky-key-998877"

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": f"bad request for key {key}"}})

    sleeps: list[float] = []
    gw = make_gateway(
        LlmConfig(),
        secrets=InMemorySecretsStore({"anthropic": key}),
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
    )
    with pytest.raises(DomainError) as ei:
        await gw.call(Purpose.narrator, MSGS, ctx=CTX)
    assert ei.value.code == ErrorCode.E_PROVIDER_REJECTED and not sleeps
    assert key not in json.dumps(ei.value.details, ensure_ascii=False)
