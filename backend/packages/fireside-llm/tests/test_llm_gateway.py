"""Exercise gateway routing, accounting and retries with the offline provider."""

from __future__ import annotations

from typing import Literal

import pytest
from tests.support.metered import run_metered
from fireside_kernel.errors import DomainError, ErrorCode, ValidationError
from fireside_models.events import UsageRecorded
from fireside_models.ids import new_usage_id
from fireside_models.llm import CallContext, Purpose, UsageQuery, UsageRecord
from fireside_llm.config import LlmConfig, ModelConfig, ModelDefaults, ProviderConfig
from fireside_llm import _pai
from fireside_llm.secrets import InMemorySecretsStore
from fireside_llm.counters import llm_call_count
from fireside_llm.testing import TestProviderControl
from pydantic import BaseModel, Field
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.usage import RequestUsage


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


INSTRUCTIONS = "You are Mara."
PROMPT = "Quinn asks where the key is."


def ctx(**kw):
    base = dict(world_id="wld_1", game_id="gam_1", job_id="job_1", seat_id="seat_1")
    base.update(kw)
    return CallContext(**base)


async def test_deterministic_and_ledger(env, make_gateway, usage_rows):
    gw = make_gateway()
    a, ua = await run_metered(gw, Purpose.seat_turn, PROMPT, instructions=INSTRUCTIONS, ctx=ctx())
    b, _ = await run_metered(gw, "seat_turn", PROMPT, instructions=INSTRUCTIONS, ctx=ctx())
    assert a == b and isinstance(a, str) and a
    outs = {(await run_metered(gw, Purpose.seat_turn, f"Prompt {i}", ctx=ctx()))[0] for i in range(12)}
    assert len(outs) > 1
    assert ua.cost_usd_micros == 0 and ua.model == "test:default" and ua.tokens_in > 0
    rows = await usage_rows(env)
    assert len(rows) == 14 and all(r.cost_usd_micros == 0 and r.outcome == "ok" for r in rows)
    assert llm_call_count.get() == 14
    assert any(isinstance(e, UsageRecorded) for e in env.events)


async def test_routing_hits_model_and_ledger_has_ctx(env, make_gateway, usage_rows):
    cfg = LlmConfig(
        models={"test:strong": ModelConfig(provider="test", model="strong", price_in=1_000_000, price_out=2_000_000)},
        slots=ModelDefaults(default="test:strong", cheap="test:default"),
    )
    gw = make_gateway(cfg)
    _, usage = await run_metered(gw, Purpose.gm_turn, PROMPT, instructions=INSTRUCTIONS, ctx=ctx())
    assert usage.model == "test:strong"
    assert usage.cost_usd_micros > 0
    rec = (await usage_rows(env))[0]
    assert (rec.world_id, rec.game_id, rec.job_id, rec.seat_id) == ("wld_1", "gam_1", "job_1", "seat_1")
    assert rec.purpose == "gm_turn" and rec.model == "test:strong" and rec.provider == "test"
    _, u2 = await run_metered(gw, Purpose.rule_sandbox, PROMPT, instructions=INSTRUCTIONS, ctx=ctx())
    assert u2.model == "test:strong"


async def test_structured_actor_turn(make_gateway):
    gw = make_gateway()
    out, _ = await run_metered(
        gw, Purpose.seat_turn, PROMPT, instructions=INSTRUCTIONS, ctx=ctx(), output_model=ActorTurn
    )
    assert isinstance(out, ActorTurn)
    assert out.speech and out.action
    assert out.structured is None and out.request_sub_channel is None and out.check_request is None
    again, _ = await run_metered(
        gw, Purpose.seat_turn, PROMPT, instructions=INSTRUCTIONS, ctx=ctx(), output_model=ActorTurn
    )
    assert again == out


async def test_generic_generator_nested(make_gateway):
    gw = make_gateway()
    out, _ = await run_metered(gw, "gm_turn", PROMPT, instructions=INSTRUCTIONS, ctx=ctx(), output_model=Nested)
    assert isinstance(out, Nested)
    assert len(out.items) == 2 and out.primary.kind == "fact" and out.count == 3 and out.mode == "a"
    assert out.target_id is None and out.tags == ()
    assert 2 <= len(out.primary.statement) <= 40 and 0 < out.primary.weight <= 1


async def test_repair_once_then_invalid(env, make_gateway, usage_rows):
    gw = make_gateway()
    TestProviderControl.invalid_output_on_call(1)
    out, usage = await run_metered(
        gw, Purpose.rule_sandbox, PROMPT, instructions=INSTRUCTIONS, ctx=ctx(), output_model=ActorTurn
    )
    assert isinstance(out, ActorTurn)
    assert (await usage_rows(env))[0].outcome == "repaired"
    TestProviderControl.reset()
    TestProviderControl.invalid_output_on_call(1, 2)
    result = None
    with pytest.raises(DomainError) as ei:
        result = await run_metered(
            gw, Purpose.rule_sandbox, PROMPT, instructions=INSTRUCTIONS, ctx=ctx(), output_model=ActorTurn
        )
    assert result is None
    assert ei.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID and ei.value.details["errors"]
    assert TestProviderControl.call_count() == 2
    outcomes = sorted(r.outcome for r in await usage_rows(env))
    assert outcomes == ["failed", "repaired"]


async def test_forbid_all_calls(make_gateway):
    gw = make_gateway()
    TestProviderControl.forbid_all_calls()
    with pytest.raises(AssertionError):
        await run_metered(gw, Purpose.rule_sandbox, PROMPT, instructions=INSTRUCTIONS, ctx=ctx())
    TestProviderControl.allow_all()
    llm_call_count.set(0)
    assert llm_call_count.get() == 0
    await run_metered(gw, Purpose.rule_sandbox, PROMPT, instructions=INSTRUCTIONS, ctx=ctx())
    assert llm_call_count.get() == 1


async def test_fail_injection_records_failed(env, make_gateway, usage_rows):
    gw = make_gateway()
    TestProviderControl.fail_on_call(1)
    with pytest.raises(DomainError) as ei:
        await run_metered(gw, Purpose.gm_turn, PROMPT, instructions=INSTRUCTIONS, ctx=ctx())
    assert ei.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE
    TestProviderControl.fail_on_call(2, code="transient")
    text, _ = await run_metered(gw, Purpose.gm_turn, PROMPT, instructions=INSTRUCTIONS, ctx=ctx())
    assert text and gw.sleeps
    assert [r.outcome for r in await usage_rows(env)].count("failed") == 1


async def test_cancel_recorded(env, make_gateway, usage_rows):
    gw = make_gateway()
    TestProviderControl.cancel_on_call(1)
    with pytest.raises(DomainError) as ei:
        await run_metered(gw, Purpose.seat_turn, PROMPT, instructions=INSTRUCTIONS, ctx=ctx())
    assert ei.value.code == ErrorCode.E_CANCELLED
    assert (await usage_rows(env))[0].outcome == "cancelled"


async def test_context_overflow(env, make_gateway):
    gw = make_gateway()
    with pytest.raises(DomainError) as ei:
        await run_metered(
            gw,
            Purpose.rule_sandbox,
            "x" * (4 * gw.resolve_model(Purpose.rule_sandbox, ctx()).context_window + 4),
            ctx=ctx(),
        )
    assert ei.value.code == ErrorCode.E_VALIDATION and ei.value.details["reason"] == "context_overflow"
    assert TestProviderControl.call_count() == 0


async def test_overflow_estimate_counts_instructions_once(make_gateway):
    instructions = "Host this game and follow the module." * 600
    messages = [
        ModelRequest(parts=[UserPromptPart(content="Begin")], instructions=instructions),
        ModelResponse(parts=[ToolCallPart(tool_name="rules_search", args={"q": "cover"}, tool_call_id="c1")]),
        ModelRequest(
            parts=[ToolReturnPart(tool_name="rules_search", content="Half cover +2", tool_call_id="c1")],
            instructions=instructions,
        ),
    ]
    once = _pai.estimate_tokens(instructions)
    gw = make_gateway()
    try:
        async with gw.metered(Purpose.gm_turn, ctx()) as meter:
            meter.spec = meter.spec.model_copy(update={"context_window": int(once * 1.5) + (meter.max_tokens or 0)})
            meter.before_request(messages, ModelRequestParameters())
            assert [m.role for m in meter.last_messages].count("system") == 1
    finally:
        gw.close()


async def test_cache_hits_count_when_only_prompt_cache_hit_tokens_is_sent(make_gateway):
    gw = make_gateway()
    try:
        async with gw.metered(Purpose.gm_turn, ctx()) as meter:
            bare = RequestUsage(input_tokens=1000, output_tokens=10, details={"prompt_cache_hit_tokens": 800})
            both = RequestUsage(
                input_tokens=1000, output_tokens=10, cache_read_tokens=600, details={"prompt_cache_hit_tokens": 600}
            )
            meter.after_response(ModelResponse(parts=[TextPart(content="OK")], usage=bare))
            meter.after_response(ModelResponse(parts=[TextPart(content="OK")], usage=both))
            meter.after_response(ModelResponse(parts=[TextPart(content="OK")], usage=RequestUsage(input_tokens=1000)))
            assert meter.tokens_cache_read == 1400
    finally:
        gw.close()


async def test_routing_rules(make_gateway):
    cfg = LlmConfig(
        models={
            "test:cheap": ModelConfig(provider="test", model="cheap"),
            "test:seat": ModelConfig(provider="test", model="seat"),
        },
        slots=ModelDefaults(default="test:default", cheap="test:cheap"),
    )
    gw = make_gateway(cfg)
    assert gw.resolve_model(Purpose.seat_turn, ctx()).id == "test:default"
    assert gw.resolve_model(Purpose.rule_sandbox, ctx()).id == "test:default"
    # The channel judge is answered only through its decision route: no text purpose resolves for it, in any slot or
    # by any override, and a seat's model never becomes its judge.
    for selection in (ctx(), ctx(model_override="test:seat")):
        with pytest.raises(ValidationError, match="answered only through the gateway's decision route"):
            gw.resolve_model(Purpose.channel_judge, selection)
    route = gw.decision_route(Purpose.channel_judge)
    assert route is not None and (route.source, route.model) == ("llm.slots.cheap", "test:cheap")
    assert gw.resolve_model(Purpose.rule_sandbox, ctx(model_override="test:seat")).id == "test:seat"
    gw.router.set_defaults(ModelDefaults(default="test:default"))
    assert gw.resolve_model(Purpose.authoring_chat, ctx()).id == "test:default"
    gw.router.set_defaults(ModelDefaults())
    with pytest.raises(DomainError) as ei:
        gw.resolve_model(Purpose.seat_turn, ctx())
    assert ei.value.code.value == "E_PROVIDER_UNAVAILABLE"


async def test_purpose_mapping_and_runtime_override_use_declared_entries(make_gateway):
    cfg = LlmConfig(
        models={"test:seat": ModelConfig(provider="test", model="seat")},
        slots=ModelDefaults(default="test:default", cheap="test:default"),
        purposes={Purpose.gm_turn: "test:seat"},
    )
    gw = make_gateway(cfg)
    assert gw.resolve_model(Purpose.gm_turn, ctx()).id == "test:seat"
    assert gw.resolve_model(Purpose.gm_turn, ctx(model_override="test:default")).id == "test:default"
    with pytest.raises(DomainError, match="Unknown configured model"):
        gw.resolve_model(Purpose.gm_turn, ctx(model_override="test:old-seat"))


async def test_only_an_explicitly_declared_model_is_selectable(make_gateway):
    model_id = "anthropic:claude-made-up-9"
    gw = make_gateway(
        LlmConfig(
            providers={"anthropic": ProviderConfig(kind="anthropic")},
            models={model_id: ModelConfig(provider="anthropic", model="claude-made-up-9", tools=True)},
            slots=ModelDefaults(default=model_id),
        ),
        secrets=InMemorySecretsStore({"anthropic": "sk-ant-abcdefgh"}),
    )
    spec = gw.resolve_model(Purpose.seat_turn, ctx())
    assert spec.id == model_id and not spec.price_known and "tools" in spec.capabilities
    assert gw.router.effective_defaults() == ModelDefaults(default=model_id, cheap=model_id)
    with pytest.raises(DomainError):
        gw.resolve_model(Purpose.seat_turn, ctx(model_override="anthropic:not-declared"))
    with pytest.raises(DomainError):
        gw.resolve_model(Purpose.seat_turn, ctx(model_override="nobody:model-x"))


async def test_replay(tmp_path, make_gateway):
    p = tmp_path / "run.json"
    p.write_text(
        '{"calls": [{"purpose": "seat_turn", "seat_id": "seat_1", "index": 0, "output": "First recorded reply"},'
        ' {"purpose": "seat_turn", "seat_id": "seat_1", "index": 1, "output": {"speech": "Second recorded reply"}}]}',
        encoding="utf-8",
    )
    gw = make_gateway(LlmConfig(model="test", test={"replay_path": str(p)}))
    assert (await run_metered(gw, Purpose.seat_turn, PROMPT, instructions=INSTRUCTIONS, ctx=ctx()))[
        0
    ] == "First recorded reply"
    out, _ = await run_metered(
        gw, Purpose.seat_turn, PROMPT, instructions=INSTRUCTIONS, ctx=ctx(), output_model=ActorTurn
    )
    assert out.speech == "Second recorded reply"
    third, _ = await run_metered(gw, Purpose.seat_turn, PROMPT, instructions=INSTRUCTIONS, ctx=ctx())
    assert third and third not in ("First recorded reply",)


async def test_env_model_switch(monkeypatch, make_gateway):
    monkeypatch.setenv("FIRESIDE_MODEL", "test")
    gw = make_gateway(LlmConfig())
    assert gw.resolve_model(Purpose.rule_sandbox, ctx()).id == "test:default"


async def test_keep_prompts(tmp_path, make_gateway):
    gw = make_gateway(LlmConfig(model="test", keep_prompts=True, prompts_dir=str(tmp_path)))
    await run_metered(gw, Purpose.rule_sandbox, PROMPT, instructions=INSTRUCTIONS, ctx=ctx())
    files = list((tmp_path / "gam_1").glob("*.json"))
    assert len(files) == 1 and "key" in files[0].read_text(encoding="utf-8")


async def test_aggregate_by_purpose(env, make_gateway):
    gw = make_gateway()
    await run_metered(gw, Purpose.rule_sandbox, PROMPT, instructions=INSTRUCTIONS, ctx=ctx())
    await run_metered(gw, Purpose.seat_turn, PROMPT, instructions=INSTRUCTIONS, ctx=ctx())
    agg = await gw.ledger.aggregate(UsageQuery(game_id="gam_1"))
    assert agg.calls == 2
    assert {p.purpose for p in agg.by_purpose} == {"rule_sandbox", "seat_turn"}


async def test_game_ledger_totals_preserve_unknown_price(env):
    async with env.write() as u:
        for unknown, cost in [(True, 0), (False, 125_000)]:
            await u.usage.add(
                UsageRecord(
                    id=new_usage_id(),
                    ts=env.clock.now(),
                    purpose="seat_turn",
                    provider="remote",
                    game_id="gam_unknown",
                    cost_usd_micros=cost,
                    cost_unknown=unknown,
                )
            )
    aggregate = await env.repos.usage.aggregate(UsageQuery(game_id="gam_unknown"))
    assert aggregate.cost_unknown is True
    assert aggregate.cost_usd_micros == 125_000
    assert aggregate.calls == 2


async def test_call_on_read_path(env, make_gateway, usage_rows):
    gw = make_gateway()
    async with env.read() as u:
        await u.worlds.list()
        await run_metered(gw, Purpose.rule_sandbox, PROMPT, instructions=INSTRUCTIONS, ctx=ctx())
    assert len(await usage_rows(env)) == 1


async def test_model_call_inside_write_transaction_is_refused(env, make_gateway):
    gw = make_gateway()
    async with env.write():
        with pytest.raises(RuntimeError, match="write transaction"):
            await run_metered(gw, Purpose.rule_sandbox, PROMPT, instructions=INSTRUCTIONS, ctx=ctx())


class Thought(BaseModel):
    text: str


async def test_call_streams_cumulative_output_when_asked(env, make_gateway):
    gw = make_gateway()
    seen: list[str] = []
    out, _ = await run_metered(
        gw, Purpose.gm_turn, PROMPT, instructions=INSTRUCTIONS, ctx=ctx(), output_model=Thought, on_output=seen.append
    )
    assert len(seen) >= 2 and all(later.startswith(earlier) for earlier, later in zip(seen, seen[1:], strict=False))
    assert Thought.model_validate_json(seen[-1]) == out
    plain: list[str] = []
    text, _ = await run_metered(
        gw, Purpose.seat_turn, PROMPT, instructions=INSTRUCTIONS, ctx=ctx(), on_output=plain.append
    )
    assert plain and plain[-1] == text
