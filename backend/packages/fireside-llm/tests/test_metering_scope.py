"""The metering scope of a logical call, the stateless shared models that read it and the pooled provider clients."""

from __future__ import annotations

import asyncio

import httpx
import pytest
from fireside_llm._pai import METERING_OBSERVER, MeteredModel, Metering, get_current_metering
from fireside_llm.config import LlmConfig, ModelConfig, ModelDefaults, ProviderConfig
from fireside_llm.secrets import InMemorySecretsStore
from fireside_llm.testing import TestProviderControl
from fireside_models.llm import CallContext, Message, Purpose
from fireside_llmkit import pool as pool_module

CTX = CallContext(game_id="gam_scope", seat_id="seat_gm")


def _messages(prompt: str) -> list[Message]:
    return [Message(role="system", content="You are the narrator."), Message(role="user", content=prompt)]


def _holds_metering(obj: object) -> bool:
    return any(isinstance(value, Metering) for value in vars(obj).values())


async def test_the_current_metering_is_the_innermost_scope_and_tasks_inherit_it(make_gateway):
    gateway = make_gateway()

    async def current() -> Metering:
        return get_current_metering()

    with pytest.raises(RuntimeError, match="outside a metered scope"):
        get_current_metering()
    async with gateway.metered(Purpose.gm_turn, CTX) as outer:
        assert get_current_metering() is outer
        async with gateway.metered(Purpose.compact, CTX) as inner:
            assert get_current_metering() is inner and inner is not outer
        assert get_current_metering() is outer
        # A task started inside the scope runs under it.
        assert await asyncio.create_task(current()) is outer
    with pytest.raises(RuntimeError, match="outside a metered scope"):
        get_current_metering()


async def test_every_call_shares_one_model_and_observer_that_hold_no_state_of_a_call(make_gateway):
    gateway = make_gateway()
    async with gateway.metered(Purpose.gm_turn, CTX) as first:
        model, observer = first.model, first.capability
    async with gateway.metered(Purpose.gm_prep, CTX.model_copy(update={"seat_id": "seat_other"})) as second:
        assert second.model is model and second.capability is observer is METERING_OBSERVER
    assert isinstance(model, MeteredModel) and gateway.model(second.spec) is model
    offline = model.wrapped.function.__self__  # pyrefly: ignore[missing-attribute]  # The offline FunctionModel.
    for part in (model, model.wrapped, observer, offline):
        assert not _holds_metering(part)


async def test_concurrent_calls_on_one_shared_model_are_each_metered_on_their_own(make_gateway, env, usage_rows):
    gateway = make_gateway()
    TestProviderControl.register_responder(Purpose.gm_turn, lambda messages, seed: "Short.")
    TestProviderControl.register_responder(Purpose.gm_prep, lambda messages, seed: "A much longer reply. " * 40)
    beat, prep = _messages("The bell tolls."), _messages("Plan the next scene in detail. " * 30)
    alone = [
        (await gateway.call(Purpose.gm_turn, beat, ctx=CTX))[1],
        (await gateway.call(Purpose.gm_prep, prep, ctx=CTX))[1],
    ]
    TestProviderControl.latency(50)
    together = await asyncio.gather(
        gateway.call(Purpose.gm_turn, beat, ctx=CTX), gateway.call(Purpose.gm_prep, prep, ctx=CTX)
    )
    assert [(u.tokens_in, u.tokens_out) for _, u in together] == [(u.tokens_in, u.tokens_out) for u in alone]
    assert alone[0].tokens_out < alone[1].tokens_out
    rows = sorted(await usage_rows(env, game_id="gam_scope"), key=lambda row: (str(row.purpose), row.tokens_out))
    assert [(row.purpose, row.tokens_out) for row in rows] == [
        (Purpose.gm_prep, alone[1].tokens_out),
        (Purpose.gm_prep, alone[1].tokens_out),
        (Purpose.gm_turn, alone[0].tokens_out),
        (Purpose.gm_turn, alone[0].tokens_out),
    ]


def _compatible() -> LlmConfig:
    return LlmConfig(
        providers={"local": ProviderConfig(kind="openai_compatible", base_url="http://llm.local/v1")},
        models={"local:chat": ModelConfig(provider="local", model="chat")},
        slots=ModelDefaults(default="local:chat"),
    )


def _chat_reply(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "created": 1,
            "model": "chat",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "Hi."}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 2, "total_tokens": 14},
        },
    )


async def test_provider_clients_are_pooled_across_calls_and_replaced_when_the_key_changes(make_gateway, monkeypatch):
    built: list[object] = []
    original = pool_module.async_http_client

    def counting(timeout_s: float, transport: httpx.BaseTransport | None = None):
        client = original(timeout_s, transport)
        built.append(client)
        return client

    monkeypatch.setattr(pool_module, "async_http_client", counting)
    keys: list[str | None] = []

    def respond(request: httpx.Request) -> httpx.Response:
        keys.append(request.headers.get("authorization"))
        return _chat_reply(request)

    secrets = InMemorySecretsStore({"local": "key-one"})
    gateway = make_gateway(_compatible(), secrets=secrets, transport=httpx.MockTransport(respond))
    for purpose in (Purpose.gm_turn, Purpose.seat_turn, Purpose.gm_turn):
        text, _ = await gateway.call(purpose, _messages("Hello."), ctx=CTX)
        assert text == "Hi."
    # Three calls of two purposes went through one client and one model.
    assert len(built) == 1 and keys == ["Bearer key-one"] * 3
    first = gateway.models.http.current("openai_compatible:local")
    assert first is not None and not first.client.is_closed
    model = gateway.model(gateway.resolve_model(Purpose.gm_turn, CTX))

    # A new key gets a new client and model at once; the old client closes once its requests had time to end.
    retire_after: list[float] = []
    real_retire = gateway.models.http._retire

    def retire_now(pooled, *, after_s: float) -> None:
        retire_after.append(after_s)
        real_retire(pooled, after_s=0)

    monkeypatch.setattr(gateway.models.http, "_retire", retire_now)
    secrets.set("local", "key-two")
    await gateway.call(Purpose.gm_turn, _messages("Hello again."), ctx=CTX)
    second = gateway.models.http.current("openai_compatible:local")
    assert second is not None and second.client is not first.client and len(built) == 2
    assert keys[-1] == "Bearer key-two" and gateway.model(gateway.resolve_model(Purpose.gm_turn, CTX)) is not model
    assert retire_after == [gateway.config.timeout_s]
    for _ in range(20):
        if first.client.is_closed:
            break
        await asyncio.sleep(0.01)
    assert first.client.is_closed and not second.client.is_closed

    # A transport swapped in later, as tests do, is honoured at once instead of the pooled client's.
    swapped: list[str] = []

    def respond_swapped(request: httpx.Request) -> httpx.Response:
        swapped.append(request.url.path)
        return _chat_reply(request)

    gateway.adapters.transport = httpx.MockTransport(respond_swapped)
    await gateway.call(Purpose.gm_turn, _messages("Hello once more."), ctx=CTX)
    third = gateway.models.http.current("openai_compatible:local")
    assert third is not None and third.client is not second.client and len(built) == 3
    assert swapped == ["/v1/chat/completions"] and len(keys) == 4

    # Closing the gateway closes the pooled clients.
    await gateway.aclose()
    assert third.client.is_closed and gateway.models.http.current("openai_compatible:local") is None


async def test_a_missing_key_fails_the_call_before_any_client_is_built(make_gateway, monkeypatch):
    built: list[float] = []
    monkeypatch.setattr(pool_module, "async_http_client", lambda timeout_s, transport=None: built.append(timeout_s))
    config = LlmConfig(
        model="anthropic:claude-sonnet-5-5",
        providers={"anthropic": ProviderConfig(kind="anthropic")},
        models={"anthropic:claude-sonnet-5-5": ModelConfig(provider="anthropic", model="claude-sonnet-5-5")},
        slots=ModelDefaults(default="anthropic:claude-sonnet-5-5"),
    )
    gateway = make_gateway(config, transport=httpx.MockTransport(_chat_reply))
    with pytest.raises(Exception, match="Configure the provider credential"):
        await gateway.call(Purpose.gm_turn, _messages("Hello."), ctx=CTX)
    assert built == []
