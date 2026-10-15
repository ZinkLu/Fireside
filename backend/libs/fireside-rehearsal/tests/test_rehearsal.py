"""rehearsal：D-010（方向不进角色上下文）、INV-2（每回合重新 hydrate）、回滚与总结失败语义、守恒、规则。"""

from types import SimpleNamespace

import pytest
from fireside_curation import NullRetrieval, NullSemanticConflictJudge, Retrieval, SemanticConflictJudge
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_llm import Gateway, InMemorySecretsStore, LlmConfig, build_gateway
from fireside_memory import (
    CacheStore,
    Compactor,
    Distiller,
    Embedder,
    GatewayTokenCounter,
    MemoryConfig,
    Monologuer,
    TokenCounter,
)
from fireside_rehearsal.application.acts import ActService
from fireside_rehearsal.application.runs import RunExecutor, RunService
from fireside_rehearsal.config import RehearsalConfig
from fireside_rehearsal.domain.model import Achievement, CandidateSketch, PlanOptions, Summary
from fireside_rehearsal.domain.ports import (
    ActorAgent,
    DirectorAgent,
    NarratorAgent,
    PostSummaryHook,
    SummaryAgent as SummaryAgentPort,
    BlockDraftSink,
    TurnDraft,
    TurnResult,
)
from fireside_rehearsal.domain.rules import axis_values, default_plan, looks_like_dialogue, validate_summary
from fireside_store import transaction_scope
from fireside_store.orm.session import close_current_session
from fireside_store.repos.caches import SqlCacheStore
from fireside_store.testing import make_env, seed
from fireside_world.domain.predicates import DEFAULT_REGISTRY, PredicateRegistry

DIRECTION_SENTINEL = "让张三察觉周衡在说谎"


class Distill:
    def model_for(self, attribution):
        return "test:distill"

    async def distill(self, segment, attribution):
        return " / ".join(e.text for e in segment.events)


class Mono:
    def model_for(self, attribution):
        return "test:mono"

    async def rewrite(self, distilled, profile, attribution):
        return f"【我·{profile.name}】" + distilled


class Compact:
    def model_for(self, attribution):
        return "test:compact"

    async def compact(self, blocks, profile, attribution):
        return " ".join(b[:10] for b in blocks)


class NoEmbedder:
    """缺省 ``retrieval = lexical`` 时不会被调用。"""

    def model_for(self, attribution):
        return "test:embed"

    async def embed(self, texts, attribution):
        raise AssertionError("embedding not configured")


async def _no_hook(act_id):
    return None


class Actor:
    def __init__(self):
        self.contexts = {}
        self.calls = 0

    async def take_turn(self, ctx, seat, hints, attribution):
        self.calls += 1
        self.contexts.setdefault(seat.seat_id, []).append(ctx.as_text())
        line = f"LINE-{seat.name}-{self.calls}"
        thought = f"THINK-{seat.name}-{self.calls}"
        if hints.on_draft is not None:  # 像引擎一样边写边报累计全文
            hints.on_draft(TurnDraft(inner=(thought[:6],)))
            hints.on_draft(TurnDraft(inner=(thought,), speech=line[:5]))
            hints.on_draft(TurnDraft(inner=(thought,), speech=line))
        return TurnResult(speech=line, inner_monologues=(thought,))


class Drafts:
    """稿纸块草稿的记录替身：按调用顺序记下 update / end。"""

    def __init__(self):
        self.log = []

    def update(self, block, text):
        self.log.append(("update", block, text))

    def end(self, unit_id):
        self.log.append(("end", unit_id, None))


class Director:
    def __init__(self):
        self.digests = {}

    async def instruct(self, direction, digest, seat, attribution, *, on_draft=None):
        self.digests[seat.name] = digest.as_text()
        if on_draft is not None:
            on_draft("DIR-")
        return f"DIR-{seat.seat_id}"

    async def pick_next(self, digest, candidates, attribution):
        return candidates[0].seat_id


class Narrator:
    def __init__(self):
        self.digests = []

    async def narrate(self, kind, source_text, digest, attribution, *, on_draft=None):
        self.digests.append(digest.as_text())
        if on_draft is not None:
            on_draft("NARR")
        return f"NARR-{kind}"


class SummaryAgent:
    def __init__(self, fail=False):
        self.fail = fail

    async def summarize(self, direction, events, facts, digest, attribution):
        if self.fail:
            raise DomainError(ErrorCode.E_PROVIDER_UNAVAILABLE, "down")
        ev = [e.id for e in events if e.kind == "speech"]
        return Summary(
            achievement=(Achievement(goal="察觉", status="partial", evidence_event_ids=tuple(ev[:1])),),
            candidates=(
                CandidateSketch(statement="张三起了疑心", source_event_ids=tuple(ev[:1]), gate1_reason="约束后续"),
                CandidateSketch(statement="无证据", source_event_ids=("evt_bogus",)),
            ),
            facts_invoked=tuple(f.id for f in facts[:1]) + ("fct_bogus",),
        )


async def _env(tmp_path, summary_fail=False):
    """建库、在容器上绑定推演需要的全部端口（替身），再种子数据。必须在第一次 load 之前绑定。"""
    from fireside_agents import AgentHost
    from fireside_rehearsal.application.quote import AgentModels

    env = await make_env(tmp_path)
    c = env.container
    gw = build_gateway(
        LlmConfig(model="test"),
        repos=env.repos,
        transaction=transaction_scope,
        clock=env.clock,
        secrets=InMemorySecretsStore(),
    )
    c.bind_instance(Gateway, gw)
    c.bind_instance(AgentModels, AgentHost(gw))
    c.bind_instance(RehearsalConfig, RehearsalConfig())
    c.bind_instance(PredicateRegistry, DEFAULT_REGISTRY)
    c.bind_instance(SemanticConflictJudge, NullSemanticConflictJudge())
    c.bind_instance(Retrieval, NullRetrieval())
    c.bind_instance(PostSummaryHook, _no_hook)
    # 记忆：确定性的蒸馏 / 独白 / 压缩替身
    c.bind_instance(MemoryConfig, MemoryConfig())
    c.bind_instance(CacheStore, SqlCacheStore(transaction_scope))
    c.bind_instance(Distiller, Distill())
    c.bind_instance(Monologuer, Mono())
    c.bind_instance(Compactor, Compact())
    c.bind_instance(Embedder, NoEmbedder())
    c.bind_instance(TokenCounter, GatewayTokenCounter(gw))
    # Agent 端口
    agents = SimpleNamespace(
        actor=Actor(),
        director=Director(),
        narrator=Narrator(),
        summary=SummaryAgent(summary_fail),
        drafts=Drafts(),
    )
    c.bind_instance(ActorAgent, agents.actor)
    c.bind_instance(BlockDraftSink, agents.drafts)
    c.bind_instance(DirectorAgent, agents.director)
    c.bind_instance(NarratorAgent, agents.narrator)
    c.bind_instance(SummaryAgentPort, agents.summary)
    s = await seed(env)
    return env, s, agents


@pytest.fixture
async def rehearsal_env(tmp_path):
    environments = []

    async def create(**kwargs):
        result = await _env(tmp_path, **kwargs)
        environments.append(result[0])
        return result

    try:
        yield create
    finally:
        await close_current_session()
        for env in reversed(environments):
            try:
                await env.container.dispose()
            finally:
                await env.db.dispose()


async def test_live_blocks_reach_exactly_the_audience_of_their_events(rehearsal_env):
    """模型边写边显示的块（D-070）：每组先若干 update、最后一次 end；每块的受众与它落库后的事件相同（INV-1）。"""
    env, s, agents = await rehearsal_env()
    runs = await env.load(RunService)
    ex = await env.load(RunExecutor)
    async with env.write():
        run = await runs.start_run(s.act_id)
    done = await ex.execute(run.id)
    assert done.status == "succeeded", done.error
    log = agents.drafts.log
    units = list(dict.fromkeys(item if op == "end" else item.unit_id for op, item, _ in log))
    for unit in units:
        ops = [op for op, item, _ in log if (item if op == "end" else item.unit_id) == unit]
        assert ops[-1] == "end" and "end" not in ops[:-1] and "update" in ops
    finals = {}
    for op, block, text in log:
        if op == "update":
            finals[(block.unit_id, block.block_id)] = (block, text)
    async with env.read() as u:
        events = await u.events.by_acts([s.act_id])
    kinds = {block.kind for block, _ in finals.values()}
    assert kinds >= {"direction_note", "speech", "inner_monologue"}
    for block, text in finals.values():
        assert block.run_id == run.id and block.act_id == s.act_id
        if block.kind == "direction_note":
            matches = [
                e for e in events if e.kind == "direction_note" and e.content.text == f"DIR-{block.recipient_seat_id}"
            ]
        else:
            matches = [e for e in events if e.kind == block.kind and e.content.text == text]
            if block.author_seat_id is not None:
                matches = [e for e in matches if e.author.seat_id == block.author_seat_id]
        assert matches, (block, text)
        assert block.audience_seat_ids == matches[0].audience_seat_ids, block
    inner = [block for block, _ in finals.values() if block.kind == "inner_monologue"]
    assert all(block.audience_seat_ids == (block.author_seat_id,) for block in inner)


async def test_direction_never_reaches_actors_and_hydrate_every_turn(rehearsal_env):
    env, s, agents = await rehearsal_env()
    actor = agents.actor
    runs = await env.load(RunService)
    ex = await env.load(RunExecutor)
    async with env.write():
        run = await runs.start_run(s.act_id)
    done = await ex.execute(run.id)
    assert done.status == "succeeded", done.error
    assert actor.calls == 6  # 3 席位 × 2 轮，每回合一次 hydrate + take_turn
    for seat_id, texts in actor.contexts.items():
        for t in texts:
            assert DIRECTION_SENTINEL not in t  # D-010
            assert f"DIR-{seat_id}" in t  # 自己的幕前指令
            for other in actor.contexts:
                if other != seat_id:
                    assert f"DIR-{other}" not in t  # 别人的指令不可见
    async with env.read() as u:
        rec = await u.act_records.get(s.act_id)
        assert rec.summary is not None
        assert len(rec.summary.candidates) == 1  # 无证据候选被剔除
        assert "fct_bogus" not in rec.summary.facts_invoked
        events = await u.events.by_acts([s.act_id])
        assert all(e.run_id == run.id for e in events)
        assert {e.kind for e in events} >= {"direction_note", "speech"}


async def test_director_note_digest_scoped_to_recipient(rehearsal_env):
    """INV-1：写给某席的幕前指令只拿这个角色知道的设定——别人的秘密不经由导演漏过去。"""
    env, s, agents = await rehearsal_env()
    runs = await env.load(RunService)
    ex = await env.load(RunExecutor)
    async with env.write():
        run = await runs.start_run(s.act_id)
    assert (await ex.execute(run.id)).status == "succeeded"
    digests = agents.director.digests
    assert "周衡是签字人之一" in digests["周衡"]  # 自己的秘密照给
    others = [name for name in digests if name != "周衡"]
    assert others
    for name in others:
        assert "周衡是签字人之一" not in digests[name]
        assert "周衡与李四是宿敌" in digests[name]  # 众所周知的照给


async def test_opening_narration_digest_has_only_common_facts(rehearsal_env):
    """INV-1：旁白写在公屏上，摘要里不带任何人的秘密，也不带私下场次与幕前指令。"""
    env, s, agents = await rehearsal_env()
    runs = await env.load(RunService)
    ex = await env.load(RunExecutor)
    async with env.read() as u:
        rec = await u.act_records.get(s.act_id)
    plan = default_plan(rec.present_seat_ids, options=PlanOptions(open_with_narration=True))
    async with env.write():
        run = await runs.start_run(s.act_id, plan=plan)
    assert (await ex.execute(run.id)).status == "succeeded"
    [digest] = agents.narrator.digests
    assert "周衡与李四是宿敌" in digest
    assert "周衡是签字人之一" not in digest
    assert "DIR-" not in digest


async def test_summary_failure_keeps_events_then_summary_only_run(rehearsal_env):
    env, s, _ = await rehearsal_env(summary_fail=True)
    runs = await env.load(RunService)
    acts = await env.load(ActService)
    ex = await env.load(RunExecutor)
    async with env.write():
        run = await runs.start_run(s.act_id)
    done = await ex.execute(run.id)
    assert done.status == "failed" and done.error.stage == "summary"
    async with env.read() as u:
        n = len(await u.events.by_acts([s.act_id]))
    assert n > 0  # D-033：演出事件保留
    ex.summarizer = SummaryAgent()
    async with env.write():
        r2 = await runs.start_run(s.act_id, summary_only=True)
    assert (await ex.execute(r2.id)).status == "succeeded"
    async with env.write():
        await acts.commit_act(s.act_id)
    async with env.read() as u:
        assert (await u.acts.get(s.act_id)).status == "committed"


async def test_semantic_model_calls_are_in_full_run_ledger(rehearsal_env):
    """比较完整账本，不能先按 run 过滤再声称归因守恒。"""
    from dataclasses import replace

    from fireside_llm import UsageQuery
    from fireside_server.adapters import LlmSemanticJudge

    env, s, _ = await rehearsal_env()
    async with env.write():
        ch = await env.repos.channels.get(s.channel_id)
        await env.repos.channels.save(replace(ch, settings=replace(ch.settings, semantic_conflicts=True)))
    executor = await env.load(RunExecutor)
    executor.semantic_judge = LlmSemanticJudge(await env.container.resolve(Gateway))
    async with env.write():
        run = await (await env.load(RunService)).start_run(s.act_id)
    done = await executor.execute(run.id)
    assert done.status == "succeeded", done.error
    async with env.read() as repos:
        all_records = await repos.usage.list(UsageQuery(), limit=1000)
        assert all_records and any(r.purpose == "conflict_semantic" for r in all_records)
        assert all(
            r.run_id == run.id and r.world_id == s.world_id and r.channel_id == s.channel_id for r in all_records
        )
        total = await repos.usage.aggregate(UsageQuery())
        assert done.usage.calls == total.calls
        assert done.usage.tokens_in == total.tokens_in
        assert done.usage.tokens_out == total.tokens_out
        assert done.usage.cost_usd_micros == total.cost_usd_micros


@pytest.mark.parametrize("failure", [None, "driver", "actor"])
async def test_advance_spent_includes_direction_and_failed_runs(rehearsal_env, monkeypatch, failure):
    from dataclasses import replace

    from fireside_channel.domain.model import Occupant
    from fireside_kernel.ids import new_usage_id
    from fireside_llm import Quote, UsageQuery, UsageRecord
    from fireside_rehearsal.application.advance import AdvanceExecutor, AdvanceService
    from fireside_rehearsal.application.quote import ActQuoteService
    from fireside_rehearsal.domain.model import Direction
    from fireside_rehearsal.domain.ports import ActOpenedHook, DriverAgent

    env, s, agents = await rehearsal_env()
    gateway = await env.container.resolve(Gateway)

    async def charge(ctx, cost, purpose):
        await gateway.ledger.record(
            UsageRecord(
                id=new_usage_id(),
                ts=env.clock.now(),
                purpose=purpose,
                provider="test",
                model="test",
                cost_usd_micros=cost,
                world_id=ctx.world_id,
                channel_id=ctx.channel_id,
                branch_id=ctx.branch_id,
                act_id=ctx.act_id,
                run_id=ctx.run_id,
                job_id=ctx.job_id,
            )
        )

    class Driver:
        calls = 0

        async def propose_direction(self, kind, digest, attribution):
            self.calls += 1
            await charge(attribution, 70, "driver_autopilot")
            if failure == "driver":
                raise DomainError(ErrorCode.E_PROVIDER_UNAVAILABLE, "direction failed")
            return Direction(text="继续", kind=kind)

    class PaidActor(Actor):
        async def take_turn(self, *args):
            await charge(args[-1], 10, "actor_turn")
            if failure == "actor":
                raise DomainError(ErrorCode.E_PROVIDER_UNAVAILABLE, "actor failed")
            return await super().take_turn(*args)

    class QuoteService:
        agent_models = SimpleNamespace()  # _model 的缺省回退是有效报价路径

        async def quote_act(self, act_id):
            return Quote(total_usd_micros=60)

    async def quote(plan, ctx):
        return Quote(total_usd_micros=70)

    monkeypatch.setattr(gateway, "quote", quote)
    driver = Driver()
    env.container.bind_instance(DriverAgent, driver)
    env.container.bind_instance(ActOpenedHook, _no_hook)
    env.container.bind_instance(ActorAgent, PaidActor())
    env.container.provide(ActQuoteService, QuoteService())
    async with env.write():
        await (await env.load(ActService)).discard_draft(s.act_id)
        seat = await env.repos.seats.driver_seat(s.channel_id)
        await env.repos.seats.save(replace(seat, occupant=Occupant(kind="agent")))
        task = await (await env.load(AdvanceService)).create_advance(
            s.branch_id, acts=1, budget_usd_micros=1000, auto_commit=False
        )
    executor = await env.load(AdvanceExecutor)
    done = await executor.execute(task.id)
    all_usage = await env.repos.usage.aggregate(UsageQuery())
    assert done.spent_usd_micros == all_usage.cost_usd_micros
    assert done.spent_usd_micros == {None: 130, "driver": 70, "actor": 80}[failure]
    assert done.status == ("succeeded" if failure is None else "failed")
    assert len(done.run_ids) == (0 if failure == "driver" else 1)
    if done.run_ids:
        # 同一条记录同时有 job/run 归因，只算一次；重复 run 关联也不会重复计费。
        from fireside_llm import CallContext
        from fireside_rehearsal.application.advance import task_spent

        await charge(CallContext(job_id=task.id, run_id=done.run_ids[0]), 23, "summary")
        assert await task_spent(env.repos.usage, replace(done, run_ids=done.run_ids * 2)) == done.spent_usd_micros + 23
    # 预算小于拟方向估算时，连必经的方向调用也不会发生。
    async with env.write():
        branch = await env.repos.branches.get(s.branch_id)
        if branch.draft_act_id:
            await (await env.load(ActService)).discard_draft(branch.draft_act_id)
        task2 = await (await env.load(AdvanceService)).create_advance(
            s.branch_id, acts=1, budget_usd_micros=69, auto_commit=False
        )
    denied = await executor.execute(task2.id)
    assert denied.status == "failed" and denied.error.code == "E_BUDGET_EXCEEDED"
    assert denied.spent_usd_micros == 0 and driver.calls == 1


async def test_commit_preconditions_and_redo(rehearsal_env):
    env, s, _ = await rehearsal_env()
    runs = await env.load(RunService)
    acts = await env.load(ActService)
    async with env.write():
        with pytest.raises(DomainError) as ei:
            await acts.commit_act(s.act_id)
        assert ei.value.code == ErrorCode.E_SUMMARY_REQUIRED
        run = await runs.start_run(s.act_id)
        with pytest.raises(DomainError) as ei:
            await runs.start_run(s.act_id)
        assert ei.value.code == ErrorCode.E_RUN_ACTIVE
        cancelled = await runs.request_cancel(run.id)  # 没有执行器登记这个 run：直接回滚
        assert cancelled.status == "cancelled"
    ex = await env.load(RunExecutor)
    async with env.write():
        run = await runs.start_run(s.act_id)
    await ex.execute(run.id)
    async with env.write():
        await acts.redo(s.act_id)
    async with env.read() as u:
        assert await u.events.by_acts([s.act_id]) == []
        rec = await u.act_records.get(s.act_id)
        assert rec.summary is None and rec.direction.text == DIRECTION_SENTINEL


async def test_rules():
    assert looks_like_dialogue("张三说：「你来了。」") is True
    assert looks_like_dialogue("张三：你来了\n李四：嗯") is True
    assert looks_like_dialogue("「钥匙」在桌上") is False
    assert axis_values("life") == ("杀", "不杀")
    with pytest.raises(DomainError):
        axis_values("none")
    with pytest.raises(DomainError):
        axis_values("cost", ["张三"])
    s = validate_summary(Summary(candidates=(CandidateSketch(statement="x", source_event_ids=("e9",)),)), ["e1"], [])
    assert s.candidates == ()


def test_run_and_advance_cancellation_have_separate_typed_entries():
    from fireside_ioc import ApplicationContainer
    from fireside_kernel.ids import new_run_id, new_task_id
    from fireside_rehearsal.application.runs import RunCancelledError, RunCoordinator

    coordinator = RunCoordinator(container=ApplicationContainer())
    run_id, task_id = new_run_id(), new_task_id()
    coordinator.register(run_id)
    coordinator.register_advance(task_id)
    assert coordinator.cancel_advance(task_id)
    with pytest.raises(RunCancelledError):
        coordinator.check_advance(task_id)
    coordinator.check(run_id)
    assert coordinator.is_registered(run_id)
    coordinator.unregister_advance(task_id)
    assert not coordinator.cancel_advance(task_id)
    assert not coordinator.is_advance_cancelled(task_id)
    assert coordinator.cancel(run_id)
    with pytest.raises(RunCancelledError):
        coordinator.check(run_id)


async def test_candidate_citing_direction_note_is_dropped(rehearsal_env):
    """私密来源（导演指令）不是世界里发生的事：引用它的候选被确定性拒收。"""
    env, s, _ = await rehearsal_env()
    runs = await env.load(RunService)
    ex = await env.load(RunExecutor)

    class PrivateCitingSummary:
        async def summarize(self, direction, events, facts, digest, attribution):
            notes = [e.id for e in events if e.kind == "direction_note"]
            speech = [e.id for e in events if e.kind == "speech"]
            return Summary(
                candidates=(
                    CandidateSketch(
                        statement="只有指令里说的秘密身份", source_event_ids=tuple(notes[:1]), gate1_reason="r"
                    ),
                    CandidateSketch(
                        statement="混合来源的候选", source_event_ids=tuple([speech[0], notes[0]]), gate1_reason="r"
                    ),
                    CandidateSketch(statement="台词当众说过的事", source_event_ids=tuple(speech[:1]), gate1_reason="r"),
                )
            )

    ex.summarizer = PrivateCitingSummary()
    async with env.write():
        run = await runs.start_run(s.act_id)
    assert (await ex.execute(run.id)).status == "succeeded"
    async with env.read() as u:
        rec = await u.act_records.get(s.act_id)
        candidates = await u.candidates.list_for_act(s.act_id)
    assert [c.statement for c in rec.summary.candidates] == ["台词当众说过的事"]
    assert [c.statement for c in candidates if c.status == "pending"] == ["台词当众说过的事"]


async def test_summary_candidates_cannot_cite_private_events():
    s = validate_summary(
        Summary(
            achievement=(Achievement(goal="g", status="achieved", evidence_event_ids=("e1", "note1")),),
            candidates=(
                CandidateSketch(statement="公开证据", source_event_ids=("e1",)),
                CandidateSketch(statement="指令来源", source_event_ids=("note1",)),
                CandidateSketch(statement="混合来源", source_event_ids=("e1", "note1")),
            ),
        ),
        ["e1", "note1"],
        [],
        private_event_ids=["note1"],
    )
    assert [c.statement for c in s.candidates] == ["公开证据"]
    # 方向达成的证据不受候选来源规则限制（指令本身可以佐证执行情况）
    assert s.achievement[0].evidence_event_ids == ("e1", "note1")


async def test_unresolved_statement_downgrades_affirmative_triple():
    from fireside_kernel.triple import Triple

    unresolved = CandidateSketch(
        statement="指称摆上桌，本人始终未认未否",
        structured=Triple(subject="ent_a", predicate="status_is", object={"literal": "被指称的身份"}),
        source_event_ids=("e1",),
    )
    pending_literal = CandidateSketch(
        statement="一行字尚未落定",
        structured=Triple(subject="ent_a", predicate="holds", object={"literal": "待办事项（未定）"}),
        source_event_ids=("e1",),
    )
    plain = CandidateSketch(
        statement="门已经锁上",
        structured=Triple(subject="ent_a", predicate="status_is", object={"literal": "锁闭"}),
        source_event_ids=("e1",),
    )
    s = validate_summary(Summary(candidates=(unresolved, pending_literal, plain)), ["e1"], [])
    assert s.candidates[0].structured is None and s.candidates[0].statement
    assert s.candidates[1].structured is not None  # 三元组自身保留未决标记，不算升格
    assert s.candidates[2].structured is not None
