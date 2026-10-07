"""独白长度通过真实网关校验/修复；完整文本、失败账本与剧情回滚不混为一谈。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Generator, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal, cast

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fireside_agents.model import AgentProfile, AgentTrace, MonologuePolicy, default_profile
from fireside_agents.monologue import InnerContext, InnerVoice
from fireside_channel.domain.model import Event
from fireside_kernel.context import write_transaction
from fireside_kernel.ids import ActId, BranchId, ChannelId, RunId, SeatId, new_run_id
from fireside_llm import CallContext, Gateway, InMemorySecretsStore, LlmConfig, Message, UsageQuery, UsageRecord, _pai
from fireside_llm.config import (
    CompatibleEndpoint,
    LimitsConfig,
    ModelDefaults,
    ModelOverride,
    ProvidersConfig,
    RetryConfig,
)
from fireside_llm.testing import TestProviderControl
from fireside_server.container import Container
from fireside_store import transaction_scope
from fireside_store.orm.session import close_current_session
from fireside_store.testing import make_env, seed

# HTTP/SDK 原始 JSON 是开放载荷；领域断言使用下方的有类型 SQLite 记录。
Json = dict[str, Any]
Mode = Literal["on_demand", "every_turn"]
API = "/api/v1"
LIMIT = 40
LONG = "这段念头需要完整重写，不能直接切去后面的意思。" * 4
COMPLETE = "我先听完，再决定是否开口。"
SPEECH = "我先听着。"


@dataclass(frozen=True, kw_only=True)
class Scene:
    channel_id: ChannelId
    branch_id: BranchId
    act_id: ActId
    seat_id: SeatId


@dataclass(frozen=True, kw_only=True)
class Stored:
    events: tuple[Event, ...]
    usage: tuple[UsageRecord, ...]
    traces: tuple[AgentTrace, ...]


@pytest.fixture(autouse=True)
def _reset_provider(monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    original = {purpose: TestProviderControl.responder(purpose) for purpose in ("actor_turn", "inner_monologue")}
    TestProviderControl.reset()
    monkeypatch.setattr(_pai, "TEST_MODEL_TOOL_PLAN", ("inner_monologue",))

    def actor_reply(messages: Sequence[Message], seed: int) -> str:
        return json.dumps({"speech": SPEECH}, ensure_ascii=False)

    TestProviderControl.register_responder("actor_turn", actor_reply)
    yield
    for purpose, responder in original.items():
        TestProviderControl.unregister_responder(purpose)
        if responder is not None:
            TestProviderControl.register_responder(purpose, responder)
    TestProviderControl.reset()


def _scene(client: TestClient, mode: Mode) -> Scene:
    response = client.post(f"{API}/samples/gray-harbor/install")
    assert response.status_code == 201, response.text
    sample = response.json()
    response = client.get(f"{API}/channels/{sample['channel_id']}/seats")
    assert response.status_code == 200, response.text
    seat = next(s for s in response.json() if s["role"] == "character")
    response = client.put(
        f"{API}/channels/{sample['channel_id']}/agents",
        json={"role": "actor", "seat_id": seat["id"], "monologue": {"mode": mode, "max_chars": LIMIT}},
    )
    assert response.status_code == 200, response.text
    assert response.json()["monologue"] == {"mode": mode, "max_chars": LIMIT}
    return Scene(
        channel_id=ChannelId(sample["channel_id"]),
        branch_id=BranchId(sample["branch_id"]),
        act_id=ActId(sample["act_id"]),
        seat_id=SeatId(seat["id"]),
    )


def _respond_inner(*outputs: str) -> list[str]:
    seen: list[str] = []

    def reply(messages: Sequence[Message], seed: int) -> str:
        assert not write_transaction.get()
        text = outputs[min(len(seen), len(outputs) - 1)]
        seen.append(text)
        return json.dumps({"text": text}, ensure_ascii=False)

    TestProviderControl.register_responder("inner_monologue", reply)
    return seen


def _start(client: TestClient, scene: Scene, rounds: int = 1) -> RunId:
    response = client.post(
        f"{API}/acts/{scene.act_id}/runs",
        json={"plan": {"phases": [{"rounds": rounds, "seat_order": [scene.seat_id]}]}},
    )
    assert response.status_code == 202, response.text
    return RunId(response.json()["id"])


async def _stored(container: Container, scene: Scene, run_id: RunId | None) -> Stored:
    try:
        return Stored(
            events=tuple(await container.repos.events.by_acts([scene.act_id])),
            usage=tuple(await container.repos.usage.list(UsageQuery(act_id=scene.act_id, run_id=run_id), limit=100)),
            traces=tuple(await container.repos.agent_traces.list(act_id=scene.act_id, run_id=run_id, limit=100)),
        )
    finally:
        await close_current_session()


def _proof(client: TestClient, scene: Scene, run_id: RunId | None = None) -> Stored:
    container = cast(Container, cast(FastAPI, client.app).state.container)
    assert client.portal is not None
    return client.portal.call(_stored, container, scene, run_id)


def _inner_history(run_id: RunId) -> list[Json]:
    return [
        call
        for call in TestProviderControl.history()
        if call["purpose"] == "inner_monologue" and call["run_id"] == run_id
    ]


@pytest.mark.parametrize("mode", ["on_demand", "every_turn"])
def test_overlong_inner_is_rewritten_once_then_only_complete_text_is_committed(
    client: TestClient, run_waiter: Callable[[str], Json], mode: Mode
) -> None:
    scene = _scene(client, mode)
    seen = _respond_inner(LONG, COMPLETE)
    run_id = _start(client, scene)
    done = run_waiter(run_id)
    assert done["status"] == "succeeded", done
    assert seen == [LONG, COMPLETE]
    assert [call["repair"] for call in _inner_history(run_id)] == [False, True]
    stored = _proof(client, scene, run_id)
    thoughts = [event for event in stored.events if event.run_id == run_id and event.kind == "inner_monologue"]
    assert [event.content.text for event in thoughts] == [COMPLETE]
    assert thoughts[0].audience_seat_ids == (scene.seat_id,)
    assert thoughts[0].author.seat_id == scene.seat_id
    assert LONG[:LIMIT] not in [event.content.text for event in stored.events]
    inner_usage = [row for row in stored.usage if row.purpose == "inner_monologue"]
    assert len(inner_usage) == 1 and inner_usage[0].outcome == "repaired"
    assert inner_usage[0].tokens_in > 0 and inner_usage[0].tokens_out > 0
    traces = [trace for trace in stored.traces if trace.purpose == "actor_turn"]
    assert len(traces) == 1 and traces[0].outcome == "ok"
    assert traces[0].inner_monologues == (COMPLETE,) and not traces[0].dry_run
    actor_usage = next(row for row in stored.usage if row.purpose == "actor_turn")
    assert (traces[0].tokens_in, traces[0].tokens_out, traces[0].cost_usd_micros) == (
        actor_usage.tokens_in,
        actor_usage.tokens_out,
        actor_usage.cost_usd_micros,
    )


@pytest.mark.parametrize("mode", ["on_demand", "every_turn"])
def test_repeated_overlong_inner_rolls_back_story_but_keeps_failed_usage_and_available_actor_trace(
    client: TestClient, run_waiter: Callable[[str], Json], mode: Mode
) -> None:
    scene = _scene(client, mode)
    response = client.post(f"{API}/acts/{scene.act_id}/narration", json={"text": "推演前，门还关着。"})
    assert response.status_code == 201, response.text
    before = _proof(client, scene).events
    seen = _respond_inner(COMPLETE, LONG, LONG)
    run_id = _start(client, scene, rounds=2)
    done = run_waiter(run_id)
    assert done["status"] == "failed", done
    assert done["error"]["code"] == "E_MODEL_OUTPUT_INVALID"
    assert seen == [COMPLETE, LONG, LONG]
    assert [call["repair"] for call in _inner_history(run_id)] == [False, False, True]
    stored = _proof(client, scene, run_id)
    assert stored.events == before
    assert not any(event.run_id == run_id for event in stored.events)
    inner_usage = [row for row in stored.usage if row.purpose == "inner_monologue"]
    assert sorted(row.outcome for row in inner_usage) == ["failed", "ok"]
    assert all(row.tokens_in > 0 and row.tokens_out > 0 for row in inner_usage)
    traces = [trace for trace in stored.traces if trace.purpose == "actor_turn"]
    assert len(traces) == (2 if mode == "on_demand" else 1)
    assert any(trace.outcome == "ok" and trace.inner_monologues == (COMPLETE,) for trace in traces)
    if mode == "on_demand":
        failed = next(trace for trace in traces if trace.outcome == "failed")
        assert failed.requests == 1 and failed.output is None and failed.inner_monologues == ()
        assert failed.error is not None and "E_MODEL_OUTPUT_INVALID" in failed.error
        assert failed.tool_calls[-1].name == "inner_monologue" and failed.tool_calls[-1].error is not None
        failed_usage = next(row for row in stored.usage if row.purpose == "actor_turn" and row.outcome == "failed")
        assert (failed.tokens_in, failed.tokens_out, failed.cost_usd_micros) == (
            failed_usage.tokens_in,
            failed_usage.tokens_out,
            failed_usage.cost_usd_micros,
        )
        assert failed.tokens_in > 0 and failed.tokens_out > 0
    else:
        # every_turn 在演员模型启动前想；第二回合失败只有独白账本，没有虚构演员请求或 trace。
        assert all(trace.outcome == "ok" for trace in traces)
        assert len([row for row in stored.usage if row.purpose == "actor_turn"]) == 1


@pytest.mark.parametrize("mode", ["on_demand", "every_turn"])
@pytest.mark.parametrize(
    ("raw", "expected"),
    [(" \n\t ", "……"), (" \n\t" + "念" * 20 + "\n\n" + "头" * 19 + " \t", "念" * 20 + " " + "头" * 19)],
    ids=["blank", "normalized-exact-boundary"],
)
def test_blank_and_normalized_boundary_preserve_existing_behavior_without_repair(
    client: TestClient, run_waiter: Callable[[str], Json], mode: Mode, raw: str, expected: str
) -> None:
    scene = _scene(client, mode)
    seen = _respond_inner(raw)
    run_id = _start(client, scene)
    done = run_waiter(run_id)
    assert done["status"] == "succeeded", done
    assert seen == [raw] and [call["repair"] for call in _inner_history(run_id)] == [False]
    stored = _proof(client, scene, run_id)
    assert [event.content.text for event in stored.events if event.kind == "inner_monologue"] == [expected]
    assert len(expected) <= LIMIT
    assert next(row for row in stored.usage if row.purpose == "inner_monologue").outcome == "ok"


async def test_shared_inner_voice_isolates_concurrent_profile_limits_with_real_sdk_http_and_sqlite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = await make_env(tmp_path)
    gateway: Gateway | None = None
    clients: list[httpx2.AsyncClient] = []
    try:
        seeded = await seed(env)
        await close_current_session()
        both_started = asyncio.Event()
        requests: dict[str, list[Json]] = {"短限": [], "长限": []}
        common = "我还得把事情想完整。" * 6
        assert LIMIT < len(common) <= 120

        async def handle(request: httpx2.Request) -> httpx2.Response:
            assert not write_transaction.get()
            assert str(request.url) == "https://api.deepseek.com/beta/chat/completions"
            body = json.loads(await request.aread())
            assert body["thinking"] == {"type": "disabled"}
            assert body["max_tokens"] == 128 and body.get("stream", False) is False
            system = "\n".join(m["content"] for m in body["messages"] if m["role"] == "system")
            name = "短限" if "你是短限" in system else "长限"
            hard_limit, soft_target = (40, 30) if name == "短限" else (120, 90)
            assert f"全文最多 {hard_limit} 个字符" in system
            assert "汉字、其他文字、标点和空格都计数" in system
            assert f"先按约 {soft_target} 个字符规划" in system
            assert "此刻最相关的一两个念头" in system and "保留关键条件和不确定性" in system
            requests[name].append(body)
            attempt = len(requests[name])
            if attempt == 1:
                if all(requests.values()):
                    both_started.set()
                await asyncio.wait_for(both_started.wait(), timeout=5)
            else:
                assert name == "短限" and attempt == 2
                feedback = "\n".join(m["content"] for m in body["messages"] if m["role"] == "tool")
                assert "独白超过 40 字符上限" in feedback and f"当前 {len(common)} 字符" in feedback
                assert "全文最多 40 个字符" in feedback and "先按约 30 个字符规划" in feedback
                assert "汉字、其他文字、标点和空格都计数" in feedback
                assert "保留关键条件和不确定性" in feedback and "请重写完整念头" in feedback
            output_tool = next(
                t["function"]["name"] for t in body["tools"] if "text" in t["function"]["parameters"]["properties"]
            )
            output = COMPLETE if name == "短限" and attempt == 2 else common
            return httpx2.Response(
                200,
                json={
                    "id": f"{name}-{attempt}",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "deepseek-flash",
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "tool_calls",
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": f"call-{name}-{attempt}",
                                        "type": "function",
                                        "function": {"name": output_tool, "arguments": json.dumps({"text": output})},
                                    }
                                ],
                            },
                        }
                    ],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 7, "total_tokens": 107},
                },
            )

        def client_factory(timeout_s: float, transport: object) -> httpx2.AsyncClient:
            client = httpx2.AsyncClient(transport=httpx2.MockTransport(handle), timeout=timeout_s, trust_env=False)
            clients.append(client)
            return client

        monkeypatch.setattr(_pai, "_client", client_factory)
        from fireside_llm import build_gateway

        model = "inner-length:deepseek-flash"
        gateway = build_gateway(
            LlmConfig(
                limits=LimitsConfig(default_max_output_tokens=128, per_provider_concurrency=2),
                retry=RetryConfig(max_retries=0),
                providers=ProvidersConfig(
                    compatible=[
                        CompatibleEndpoint(
                            name="inner-length",
                            base_url="https://api.deepseek.com/beta",
                            discover=False,
                            models=["deepseek-flash"],
                            max_concurrency=2,
                        )
                    ]
                ),
                models={
                    model: ModelOverride(
                        provider="openai_compatible:inner-length",
                        model_name="deepseek-flash",
                        capabilities=["tools"],
                        context_window=65536,
                        max_output_tokens=128,
                        price_in=1_000_000,
                        price_out=2_000_000,
                        local=False,
                    )
                },
            ),
            repos=env.repos,
            transaction=transaction_scope,
            clock=env.clock,
            secrets=InMemorySecretsStore({"inner-length": "offline-test-key"}),
        )
        gateway.router.set_defaults(ModelDefaults(default=model))
        voice = InnerVoice(gateway)
        short = replace(
            default_profile(seeded.channel_id, "actor", seeded.seat_ids["张三"]),
            monologue=MonologuePolicy(max_chars=LIMIT),
        )
        long = replace(
            default_profile(seeded.channel_id, "actor", seeded.seat_ids["李四"]),
            monologue=MonologuePolicy(max_chars=120),
        )
        run_id = new_run_id()

        async def speak(profile: AgentProfile, name: str) -> str:
            try:
                return await voice.aspeak(
                    profile,
                    InnerContext(name=name),
                    "此刻",
                    CallContext(
                        channel_id=seeded.channel_id, act_id=seeded.act_id, seat_id=profile.seat_id, run_id=run_id
                    ),
                )
            finally:
                await close_current_session()

        result = await asyncio.gather(speak(short, "短限"), speak(long, "长限"))
        assert result == [COMPLETE, common]
        assert [len(requests[name]) for name in ("短限", "长限")] == [2, 1]
        assert (short.monologue.max_chars, long.monologue.max_chars) == (LIMIT, 120)
        rows = await env.repos.usage.list(UsageQuery(run_id=run_id), limit=10)
        assert len(rows) == 2
        for profile, count, outcome in [(short, 2, "repaired"), (long, 1, "ok")]:
            row = next(row for row in rows if row.seat_id == profile.seat_id)
            assert row.purpose == "inner_monologue" and row.outcome == outcome
            assert (row.tokens_in, row.tokens_out, row.cost_usd_micros) == (100 * count, 7 * count, 114 * count)
        assert await env.repos.events.by_acts([seeded.act_id]) == []
    finally:
        for client in clients:
            await client.aclose()
        if gateway is not None:
            gateway.close()
        await close_current_session()
        await env.container.dispose()
        await env.db.dispose()
