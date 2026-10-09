"""物理连续性守卫：无矛盾放行、矛盾至多重写一次（原前缀 + 附录）、检查器故障 fail-open；全部离线。"""

import json
from dataclasses import dataclass, field

import pytest
from fireside_channel.application import ChannelEventService
from fireside_channel.domain.model import Author, Content
from fireside_cli.bench import run_foundation
from fireside_cli.bench_continuity import FeedbackContext, GuardedActor, install_offline_responders
from fireside_cli.bench_observations import ContinuousHydrationHarness
from fireside_kernel.errors import ErrorCode, ProviderError
from fireside_kernel.ids import SeatId
from fireside_llm import CallContext, Purpose, UsageQuery
from fireside_llm.testing import TestProviderControl
from fireside_memory import Budget
from fireside_rehearsal.application.cast import RepoCastProvider
from fireside_rehearsal.domain.ports import SeatInfo, TurnHints, TurnResult
from fireside_server import Container, load_settings
from fireside_server.composition import CompositionService
from fireside_store import transaction_scope

DEPARTED = "周衡搁稳酒盏，理一理袖口，转身出门，走平日回署那条路。"


@dataclass
class StubActor:
    outputs: list[TurnResult]
    contexts: list = field(default_factory=list)

    async def take_turn(self, ctx, seat, hints, attribution) -> TurnResult:
        self.contexts.append(ctx)
        return self.outputs[len(self.contexts) - 1]


@dataclass
class FailingRevisionActor:
    """第二次调用（重写）抛 ProviderError，模拟重写输出反复不合 schema。"""

    draft: TurnResult
    contexts: list = field(default_factory=list)

    async def take_turn(self, ctx, seat, hints, attribution) -> TurnResult:
        self.contexts.append(ctx)
        if len(self.contexts) == 2:
            raise ProviderError(ErrorCode.E_MODEL_OUTPUT_INVALID, "offline injected revision failure", provider="test")
        return self.draft


def _contradiction_judge(messages, seed):
    payload = json.loads(messages[-1].content)
    action_event = next(e for e in payload["events"] if e["kind"] == "action")
    candidate = payload["candidate"]
    return json.dumps(
        {
            "verdict": "contradiction",
            "reason": "候选以人在桌边为前提，与最后有据的离场状态冲突。",
            "history_basis": [{"event_id": action_event["id"], "exact_quote": action_event["text"]}],
            "candidate_start": {"field": "action", "exact_quote": candidate["action"][:12], "occurrence": 0},
            "transitions": [],
            "material_unknowns": [],
        },
        ensure_ascii=False,
    )


@pytest.fixture(autouse=True)
def _offline_responders():
    TestProviderControl.reset()
    install_offline_responders()
    yield
    TestProviderControl.unregister_responder(Purpose.continuity_extract)
    TestProviderControl.unregister_responder(Purpose.continuity_judge)
    TestProviderControl.reset()


@pytest.fixture
async def container(tmp_path):
    c = Container(load_settings([], home=tmp_path / "home", overrides={"model": "test", "memory": {"prewarm": False}}))
    await c.start()
    try:
        yield c
    finally:
        await c.shutdown()


async def _seeded_turn(container):
    """装好示例并落一条本人离场动作；返回 (ctx, seat_info, attribution, event_text)。"""
    ids, _ = await (await container.load(CompositionService)).install_sample("gray-harbor", fresh=True)
    seat = next(s for s in await container.repos.seats.by_channel(ids.channel_id) if s.entity_id)
    events = await container.load(ChannelEventService)
    cast = await container.load(RepoCastProvider)
    async with transaction_scope():
        await events.append_event(
            cast,
            channel_id=ids.channel_id,
            act_id=ids.act_id,
            kind="action",
            author=Author.seat(seat.id),
            content=Content(text=DEPARTED),
        )
    harness = await container.load(ContinuousHydrationHarness)
    ctx = await harness.hydrate(seat.id, ids.act_id, None, Budget(model_id="test:default", context_window=200000), None)
    entity = await container.repos.entities.get(seat.entity_id)
    seat_info = SeatInfo(seat_id=seat.id, entity_id=seat.entity_id, name=entity.name if entity else "某人")
    attribution = CallContext(channel_id=ids.channel_id, act_id=ids.act_id, seat_id=SeatId(seat.id))
    return ctx, seat_info, attribution


async def test_guard_passes_clean_candidate_without_rewrite(container):
    ctx, seat_info, attribution = await _seeded_turn(container)
    draft = TurnResult(speech="我回来了。", action="推门进屋，回到桌边。")
    stub = StubActor(outputs=[draft])
    guard = GuardedActor(actor=stub, container=container, gateway=container.gateway)

    result = await guard.take_turn(ctx, seat_info, TurnHints(), attribution)

    assert result is draft and len(stub.contexts) == 1
    assert len(guard.guards) == 1
    record = guard.guards[0]
    assert record.verdict == "no_supported_contradiction" and record.rewritten is False
    assert record.failure is None and record.judgment is not None and len(record.usage) == 2
    assert record.candidate["speech"] == "我回来了。"
    assert len(record.history_event_ids) >= 1
    ledger_purposes = {r.purpose for r in await container.repos.usage.list(UsageQuery())}
    assert {Purpose.continuity_extract.value, Purpose.continuity_judge.value} <= ledger_purposes


async def test_guard_rewrites_exactly_once_on_contradiction(container):
    ctx, seat_info, attribution = await _seeded_turn(container)
    draft = TurnResult(speech="各位慢坐。", action="在桌边归稳酒盏，朝三人略一颔首。")
    revision = TurnResult(speech="我折回来取个东西。", action="推门进屋，走回桌边。")
    stub = StubActor(outputs=[draft, revision])

    TestProviderControl.register_responder(Purpose.continuity_judge, _contradiction_judge)
    guard = GuardedActor(actor=stub, container=container, gateway=container.gateway)

    result = await guard.take_turn(ctx, seat_info, TurnHints(), attribution)

    assert result is revision and len(stub.contexts) == 2  # 恰一次重写
    original, retry = stub.contexts
    assert isinstance(retry, FeedbackContext)
    assert retry.as_text().startswith(original.as_text())  # 重写 prompt 以原上下文为前缀
    appendix = retry.as_text()[len(original.as_text()) :]
    assert "在桌边归稳酒盏" in appendix  # 未执行草稿
    assert "contradiction" in appendix  # 未编辑判定 JSON
    assert DEPARTED in appendix  # 判定引用的历史事件原文
    record = guard.guards[0]
    assert record.rewritten is True and record.verdict == "contradiction"
    assert record.revision == {
        "speech": revision.speech,
        "action": revision.action,
        "structured": None,
        "request_sub_channel": None,
        "check_request": None,
    }


async def test_guard_fails_open_when_revision_errors(container):
    """重写调用抛 ProviderError：放行原候选、记录 revision_failed、不向上传播。"""
    ctx, seat_info, attribution = await _seeded_turn(container)
    draft = TurnResult(speech="各位慢坐。", action="在桌边归稳酒盏，朝三人略一颔首。")
    stub = FailingRevisionActor(draft=draft)
    TestProviderControl.register_responder(Purpose.continuity_judge, _contradiction_judge)
    guard = GuardedActor(actor=stub, container=container, gateway=container.gateway)

    result = await guard.take_turn(ctx, seat_info, TurnHints(), attribution)

    assert result is draft and len(stub.contexts) == 2  # 放行原候选；重写恰尝试过一次
    assert isinstance(stub.contexts[1], FeedbackContext)
    assert len(guard.guards) == 1
    record = guard.guards[0]
    assert record.verdict == "contradiction" and record.rewritten is False and record.revision is None
    assert record.failure is not None and record.failure.startswith("revision_failed: ProviderError")


async def test_guard_fails_open_when_checker_errors(container):
    ctx, seat_info, attribution = await _seeded_turn(container)
    draft = TurnResult(speech="我回来了。", action="推门进屋。")
    stub = StubActor(outputs=[draft])
    TestProviderControl.fail_always("unavailable")
    guard = GuardedActor(actor=stub, container=container, gateway=container.gateway)
    try:
        result = await guard.take_turn(ctx, seat_info, TurnHints(), attribution)
    finally:
        TestProviderControl.reset()

    assert result is draft and len(stub.contexts) == 1  # 放行原候选，不重写
    assert len(guard.guards) == 1
    record = guard.guards[0]
    assert record.failure is not None and record.verdict is None and record.rewritten is False


async def test_foundation_with_continuity_guard_runs_offline(container, tmp_path):
    report = await run_foundation(
        container,
        sample="gray-harbor",
        acts=2,
        fork_at=1,
        budget_usd_micros=5_000_000,
        out_dir=tmp_path / "reports",
        confirm=True,
        continuity_guard=True,
    )
    assert report["truncated"] is False
    assert report["meta"]["offline"] is True
    assert report["meta"]["spec"]["continuity_guard"] is True
    guards = report["raw"]["guards"]
    assert 0 < len(guards) <= len(report["raw"]["turns"])
    assert all(g["failure"] is None for g in guards)
    assert {g["verdict"] for g in guards} == {"no_supported_contradiction"}
    assert not any(g["rewritten"] for g in guards)
    ledger_purposes = {r["purpose"] for r in report["ledger"]}
    assert {"continuity_extract", "continuity_judge"} <= ledger_purposes
    persisted = json.loads(open(report["files"][0]).read())
    assert persisted["raw"]["guards"] == guards
