"""AC-LLM-02/03/04, T-LLM-09..13：test 提供方上的网关管线。"""

from __future__ import annotations

from typing import Literal

import pytest
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.events import UsageRecorded
from fireside_llm import UsageQuery, CallContext, LlmConfig, Message, Purpose, QuoteItem, QuotePlan, Tier
from fireside_llm.config import ModelOverride, RoutingConfig
from fireside_llm.counters import llm_call_count
from fireside_llm.testing import TestProviderControl
from pydantic import BaseModel, Field


class ActorTurn(BaseModel):
    speech: str | None = None
    action: str | None = None
    structured: dict | None = None
    request_sub_channel: "SubReq | None" = None
    check_request: "CheckReq | None" = None


class SubReq(BaseModel):
    with_seat_ids: list[str]
    reason: str


class CheckReq(BaseModel):
    skill: str
    difficulty: int = Field(ge=1, le=30)


ActorTurn.model_rebuild()


class Item(BaseModel):
    kind: Literal["fact", "rumor"]
    statement: str = Field(min_length=2, max_length=40)
    weight: float = Field(gt=0, le=1)
    source_event_ids: list[str] = Field(default_factory=list)


class Nested(BaseModel):
    title: str
    items: list[Item] = Field(min_length=2)
    primary: Item
    mode: Literal["a", "b"]
    count: int = Field(ge=3)
    note: str | None = None
    target_id: str | None = None
    tags: tuple[str, ...] = ()


MSGS = [Message("system", "你是张三。"), Message("user", "李四问你：钥匙在哪？")]


def ctx(**kw):
    base = dict(
        world_id="wld_1", channel_id="chn_1", branch_id="brn_1", act_id="act_1", run_id="run_1", seat_id="seat_1"
    )
    base.update(kw)
    return CallContext(**base)


async def test_deterministic_and_ledger(env, make_gateway, usage_rows):  # AC-LLM-03
    gw = make_gateway()
    a, ua = await gw.call(Purpose.actor_turn, MSGS, ctx=ctx())
    b, _ = await gw.call("actor_turn", MSGS, ctx=ctx())
    assert a == b and isinstance(a, str) and a
    outs = {(await gw.call(Purpose.actor_turn, [Message("user", f"第{i}句")], ctx=ctx()))[0] for i in range(12)}
    assert len(outs) > 1
    assert ua.cost_usd_micros == 0 and ua.model == "test:default" and ua.tokens_in > 0
    rows = await usage_rows(env)
    assert len(rows) == 14 and all(r.cost_usd_micros == 0 and r.outcome == "ok" for r in rows)
    assert llm_call_count.get() == 14
    assert any(isinstance(e, UsageRecorded) for e in env.events)


async def test_routing_hits_model_and_ledger_has_ctx(env, make_gateway, usage_rows):  # AC-LLM-02
    cfg = LlmConfig(
        models={"test:strong": ModelOverride(provider="test", tier="strong", price_in=1_000_000, price_out=2_000_000)},
        routing=RoutingConfig(
            tier_model={"strong": "test:strong", "standard": "test:default", "cheap": "test:default"}
        ),
    )
    gw = make_gateway(cfg)
    _, usage = await gw.call(Purpose.summary, MSGS, ctx=ctx())
    assert usage.model == "test:strong"
    assert usage.cost_usd_micros > 0
    rec = (await usage_rows(env))[0]
    assert (rec.world_id, rec.channel_id, rec.branch_id, rec.act_id, rec.run_id, rec.seat_id) == (
        "wld_1",
        "chn_1",
        "brn_1",
        "act_1",
        "run_1",
        "seat_1",
    )
    assert rec.purpose == "summary" and rec.model == "test:strong" and rec.provider == "test"
    _, u2 = await gw.call(Purpose.distill, MSGS, ctx=ctx())
    assert u2.model == "test:default"


async def test_structured_actor_turn(make_gateway):
    gw = make_gateway()
    out, _ = await gw.call(Purpose.actor_turn, MSGS, ctx=ctx(), output_schema=ActorTurn)
    assert isinstance(out, ActorTurn)
    assert out.speech and out.action
    assert out.structured is None and out.request_sub_channel is None and out.check_request is None
    again, _ = await gw.call(Purpose.actor_turn, MSGS, ctx=ctx(), output_schema=ActorTurn)
    assert again == out


async def test_generic_generator_nested(make_gateway):
    gw = make_gateway()
    out, _ = await gw.call("rulebook_extract", MSGS, ctx=ctx(), output_schema=Nested)
    assert isinstance(out, Nested)
    assert len(out.items) == 2 and out.primary.kind == "fact" and out.count == 3 and out.mode == "a"
    assert out.target_id is None and out.tags == ()
    assert 2 <= len(out.primary.statement) <= 40 and 0 < out.primary.weight <= 1


async def test_repair_once_then_invalid(env, make_gateway, usage_rows):  # AC-LLM-04
    gw = make_gateway()
    TestProviderControl.invalid_output_on_call(1)
    out, usage = await gw.call(Purpose.summary, MSGS, ctx=ctx(), output_schema=ActorTurn)
    assert isinstance(out, ActorTurn)
    assert (await usage_rows(env))[0].outcome == "repaired"
    TestProviderControl.reset()
    TestProviderControl.invalid_output_on_call(1, 2)
    result = None
    with pytest.raises(DomainError) as ei:
        result = await gw.call(Purpose.summary, MSGS, ctx=ctx(), output_schema=ActorTurn)
    assert result is None
    assert ei.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID and ei.value.details["errors"]
    assert TestProviderControl.call_count() == 2  # 只修复一次
    outcomes = sorted(r.outcome for r in await usage_rows(env))
    assert outcomes == ["failed", "repaired"]


async def test_forbid_all_calls(make_gateway):  # T-LLM-09
    gw = make_gateway()
    TestProviderControl.forbid_all_calls()
    with pytest.raises(AssertionError):
        await gw.call(Purpose.summary, MSGS, ctx=ctx())
    with pytest.raises(AssertionError):
        await gw.embed(["新文本"], ctx=ctx())
    TestProviderControl.allow_all()
    llm_call_count.set(0)
    assert llm_call_count.get() == 0
    await gw.call(Purpose.summary, MSGS, ctx=ctx())
    assert llm_call_count.get() == 1


async def test_fail_injection_records_failed(env, make_gateway, usage_rows):
    gw = make_gateway()
    TestProviderControl.fail_on_call(1)
    with pytest.raises(DomainError) as ei:
        await gw.call(Purpose.narrator, MSGS, ctx=ctx())
    assert ei.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE
    TestProviderControl.fail_on_call(2, code="transient")
    text, _ = await gw.call(Purpose.narrator, MSGS, ctx=ctx())  # 重试后成功
    assert text and gw.sleeps
    assert [r.outcome for r in await usage_rows(env)].count("failed") == 1


async def test_cancel_recorded(env, make_gateway, usage_rows):  # T-LLM-11
    gw = make_gateway()
    TestProviderControl.cancel_on_call(1)
    with pytest.raises(DomainError) as ei:
        await gw.call(Purpose.actor_turn, MSGS, ctx=ctx())
    assert ei.value.code == ErrorCode.E_CANCELLED
    assert (await usage_rows(env))[0].outcome == "cancelled"


async def test_context_overflow(env, make_gateway):  # T-LLM-13
    gw = make_gateway()
    with pytest.raises(DomainError) as ei:
        await gw.call(Purpose.summary, [Message("user", "字" * 600_000)], ctx=ctx())
    assert ei.value.code == ErrorCode.E_VALIDATION and ei.value.details["reason"] == "context_overflow"
    assert TestProviderControl.call_count() == 0


async def test_embedding_cache(env, make_gateway, usage_rows):  # T-LLM-12
    gw = make_gateway()
    v1 = await gw.embed(["雾中的港口", "黄铜钥匙", "雾中的港口"], ctx=ctx())
    assert len(v1) == 3 and v1[0] == v1[2] and len(v1[0]) == 32
    TestProviderControl.forbid_all_calls()  # 第二次全部命中缓存 → 0 次适配器调用
    v2 = await gw.embed(["黄铜钥匙", "雾中的港口"], ctx=ctx())
    assert v2 == [v1[1], v1[0]]
    rows = await usage_rows(env, purpose="embed")
    assert len(rows) == 1 and rows[0].modality == "embedding"


async def test_routing_rules(make_gateway):  # T-LLM-10
    cfg = LlmConfig(
        models={
            "test:strong": ModelOverride(provider="test", tier="strong"),
            "test:cheap": ModelOverride(provider="test", tier="cheap"),
            "test:local": ModelOverride(provider="test", tier="local", local=True),
            "test:seat": ModelOverride(provider="test", tier="standard"),
        },
        routing=RoutingConfig(tier_model={"strong": "test:strong", "standard": "test:default", "cheap": "test:cheap"}),
    )
    gw = make_gateway(cfg)
    assert gw.resolve_model(Purpose.actor_turn, ctx()).id == "test:default"
    assert gw.resolve_model(Purpose.actor_turn, ctx(is_key_act=True)).id == "test:strong"
    assert gw.resolve_model(Purpose.distill, ctx(is_key_act=True)).id == "test:cheap"  # 非提升用途
    # channel 覆盖优先于全局；model_override 最优先
    assert gw.resolve_model(Purpose.actor_turn, ctx(tier_overrides={"actor_turn": "cheap"})).id == "test:cheap"
    assert (
        gw.resolve_model(Purpose.actor_turn, ctx(tier_overrides={"actor_turn": "cheap"}, model_override="test:seat")).id
        == "test:seat"
    )
    # prefer_local 只影响 cheap / standard
    cfg2 = cfg.model_copy(deep=True)
    cfg2.routing.prefer_local = True
    gw2 = make_gateway(cfg2)
    assert gw2.resolve_model(Purpose.distill, ctx()).id == "test:local"
    assert gw2.resolve_model(Purpose.actor_turn, ctx()).id == "test:local"
    assert gw2.resolve_model(Purpose.summary, ctx()).id == "test:strong"
    assert gw2.resolve_model(Purpose.actor_turn, ctx(is_key_act=True)).id == "test:strong"
    assert gw.router.tier_for(Purpose.summary, ctx()) == Tier.strong


async def test_media_purpose_rejected(make_gateway):
    gw = make_gateway()
    with pytest.raises(DomainError):
        await gw.call(Purpose.image_generate, MSGS, ctx=ctx())


async def test_replay(tmp_path, make_gateway):
    p = tmp_path / "run.json"
    p.write_text(
        '{"calls": [{"purpose": "actor_turn", "seat_id": "seat_1", "index": 0, "output": "回放第一句"},'
        ' {"purpose": "actor_turn", "seat_id": "seat_1", "index": 1, "output": {"speech": "回放第二句"}}]}',
        encoding="utf-8",
    )
    gw = make_gateway(LlmConfig(model="test", test={"replay_path": str(p)}))
    assert (await gw.call(Purpose.actor_turn, MSGS, ctx=ctx()))[0] == "回放第一句"
    out, _ = await gw.call(Purpose.actor_turn, MSGS, ctx=ctx(), output_schema=ActorTurn)
    assert out.speech == "回放第二句"
    third, _ = await gw.call(Purpose.actor_turn, MSGS, ctx=ctx())  # 回放用尽 → 脚本
    assert third and third not in ("回放第一句",)


async def test_env_model_switch(monkeypatch, make_gateway):
    monkeypatch.setenv("FIRESIDE_MODEL", "test")
    gw = make_gateway(LlmConfig())
    assert gw.resolve_model(Purpose.summary, ctx()).id == "test:default"


async def test_keep_prompts(tmp_path, make_gateway):
    gw = make_gateway(LlmConfig(model="test", keep_prompts=True, prompts_dir=str(tmp_path)))
    await gw.call(Purpose.summary, MSGS, ctx=ctx())
    files = list((tmp_path / "run_1").glob("*.json"))
    assert len(files) == 1 and "钥匙" in files[0].read_text(encoding="utf-8")


async def test_aggregate_by_purpose_and_modality(env, make_gateway):
    gw = make_gateway()
    await gw.call(Purpose.summary, MSGS, ctx=ctx())
    await gw.call(Purpose.actor_turn, MSGS, ctx=ctx())
    await gw.embed(["一句话"], ctx=ctx())
    agg = await gw.ledger.aggregate(UsageQuery(channel_id="chn_1"))
    assert agg.calls == 3
    assert {p.purpose for p in agg.by_purpose} == {"summary", "actor_turn", "embed"}
    assert {m.modality for m in agg.by_modality} == {"text", "embedding"}
    run = await gw.ledger.sum_by_run("run_1")
    assert run.calls == 3 and run.tokens_in == agg.tokens_in


async def test_call_on_read_path(env, make_gateway, usage_rows):
    """memory.hydrate 在只读路径上调用网关：账本走自己的短写事务。"""
    gw = make_gateway()
    async with env.read() as u:
        await u.worlds.list()
        await gw.call(Purpose.distill, MSGS, ctx=ctx())
        await gw.embed(["只读事务里的嵌入"], ctx=ctx())
        await gw.quote(QuotePlan(items=(QuoteItem(purpose="distill"),)), ctx())
    assert len(await usage_rows(env)) == 2


async def test_model_call_inside_write_transaction_is_refused(env, make_gateway):
    """CONVENTIONS §3：写事务持 SQLite 写锁，模型调用不得发生在写事务里。"""
    gw = make_gateway()
    async with env.write():
        with pytest.raises(RuntimeError, match="write transaction"):
            await gw.call(Purpose.summary, MSGS, ctx=ctx())
        with pytest.raises(RuntimeError, match="write transaction"):
            await gw.embed(["新文本"], ctx=ctx())
