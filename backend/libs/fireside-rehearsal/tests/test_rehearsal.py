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
    TurnResult,
)
from fireside_rehearsal.domain.rules import axis_values, default_plan, looks_like_dialogue, validate_summary
from fireside_store import transaction_scope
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
        return TurnResult(speech=f"LINE-{seat.name}-{self.calls}")


class Director:
    def __init__(self):
        self.digests = {}

    async def instruct(self, direction, digest, seat, attribution):
        self.digests[seat.name] = digest.as_text()
        return f"DIR-{seat.seat_id}"

    async def pick_next(self, digest, candidates, attribution):
        return candidates[0].seat_id


class Narrator:
    def __init__(self):
        self.digests = []

    async def narrate(self, kind, source_text, digest, attribution):
        self.digests.append(digest.as_text())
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
        actor=Actor(), director=Director(), narrator=Narrator(), summary=SummaryAgent(summary_fail)
    )
    c.bind_instance(ActorAgent, agents.actor)
    c.bind_instance(DirectorAgent, agents.director)
    c.bind_instance(NarratorAgent, agents.narrator)
    c.bind_instance(SummaryAgentPort, agents.summary)
    s = await seed(env)
    return env, s, agents


async def test_direction_never_reaches_actors_and_hydrate_every_turn(tmp_path):
    env, s, agents = await _env(tmp_path)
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


async def test_director_note_digest_scoped_to_recipient(tmp_path):
    """INV-1：写给某席的幕前指令只拿这个角色知道的设定——别人的秘密不经由导演漏过去。"""
    env, s, agents = await _env(tmp_path)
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


async def test_opening_narration_digest_has_only_common_facts(tmp_path):
    """INV-1：旁白写在公屏上，摘要里不带任何人的秘密，也不带私下场次与幕前指令。"""
    env, s, agents = await _env(tmp_path)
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


async def test_summary_failure_keeps_events_then_summary_only_run(tmp_path):
    env, s, _ = await _env(tmp_path, summary_fail=True)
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


async def test_commit_preconditions_and_redo(tmp_path):
    env, s, _ = await _env(tmp_path)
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
