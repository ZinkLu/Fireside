"""rehearsal：D-010（方向不进角色上下文）、INV-2（每回合重新 hydrate）、回滚与总结失败语义、守恒、规则。"""

import pytest
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_llm import InMemorySecretsStore, LlmConfig, build_gateway
from fireside_memory import HydrationService
from fireside_rehearsal.application import acts as acts_uc
from fireside_rehearsal.application import runs as runs_uc
from fireside_rehearsal.domain.model import Achievement, CandidateSketch, PlanOptions, Summary
from fireside_rehearsal.domain.ports import TurnResult
from fireside_rehearsal.domain.rules import axis_values, default_plan, looks_like_dialogue, validate_summary
from fireside_store import transaction_scope
from fireside_store.repos.caches import SqlCacheStore
from fireside_store.testing import make_env, seed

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


def _executor(env, summary_fail=False):
    gw = build_gateway(
        LlmConfig(model="test"),
        repos=env.repos,
        transaction=transaction_scope,
        clock=env.clock,
        secrets=InMemorySecretsStore(),
    )
    hyd = HydrationService(
        gw, SqlCacheStore(transaction_scope), distiller=Distill(), monologuer=Mono(), compactor=Compact()
    )
    actor = Actor()
    agents = runs_uc.Agents(actor=actor, director=Director(), narrator=Narrator(), summary=SummaryAgent(summary_fail))
    ex = runs_uc.RunExecutor(
        repos=env.repos,
        transaction=transaction_scope,
        gateway=gw,
        hydration=hyd,
        agents=agents,
        coordinator=runs_uc.RunCoordinator(),
    )
    return ex, actor


async def test_direction_never_reaches_actors_and_hydrate_every_turn(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env)
    ex, actor = _executor(env)
    async with env.write() as u:
        run = await runs_uc.start_run(u, s.act_id)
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
    env = await make_env(tmp_path)
    s = await seed(env)
    ex, _ = _executor(env)
    async with env.write() as u:
        run = await runs_uc.start_run(u, s.act_id)
    assert (await ex.execute(run.id)).status == "succeeded"
    digests = ex.agents.director.digests
    assert "周衡是签字人之一" in digests["周衡"]  # 自己的秘密照给
    others = [name for name in digests if name != "周衡"]
    assert others
    for name in others:
        assert "周衡是签字人之一" not in digests[name]
        assert "周衡与李四是宿敌" in digests[name]  # 众所周知的照给


async def test_opening_narration_digest_has_only_common_facts(tmp_path):
    """INV-1：旁白写在公屏上，摘要里不带任何人的秘密，也不带私下场次与幕前指令。"""
    env = await make_env(tmp_path)
    s = await seed(env)
    ex, _ = _executor(env)
    async with env.read() as u:
        rec = await u.act_records.get(s.act_id)
    plan = default_plan(rec.present_seat_ids, options=PlanOptions(open_with_narration=True))
    async with env.write() as u:
        run = await runs_uc.start_run(u, s.act_id, plan=plan)
    assert (await ex.execute(run.id)).status == "succeeded"
    [digest] = ex.agents.narrator.digests
    assert "周衡与李四是宿敌" in digest
    assert "周衡是签字人之一" not in digest
    assert "DIR-" not in digest


async def test_summary_failure_keeps_events_then_summary_only_run(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env)
    ex, _ = _executor(env, summary_fail=True)
    async with env.write() as u:
        run = await runs_uc.start_run(u, s.act_id)
    done = await ex.execute(run.id)
    assert done.status == "failed" and done.error.stage == "summary"
    async with env.read() as u:
        n = len(await u.events.by_acts([s.act_id]))
    assert n > 0  # D-033：演出事件保留
    ex.agents.summary = SummaryAgent()
    async with env.write() as u:
        r2 = await runs_uc.start_run(u, s.act_id, summary_only=True)
    assert (await ex.execute(r2.id)).status == "succeeded"
    async with env.write() as u:
        await acts_uc.commit_act(u, s.act_id)
    async with env.read() as u:
        assert (await u.acts.get(s.act_id)).status == "committed"


async def test_commit_preconditions_and_redo(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env)
    async with env.write() as u:
        with pytest.raises(DomainError) as ei:
            await acts_uc.commit_act(u, s.act_id)
        assert ei.value.code == ErrorCode.E_SUMMARY_REQUIRED
        run = await runs_uc.start_run(u, s.act_id)
        with pytest.raises(DomainError) as ei:
            await runs_uc.start_run(u, s.act_id)
        assert ei.value.code == ErrorCode.E_RUN_ACTIVE
        cancelled = await runs_uc.request_cancel(u, run.id, runs_uc.RunCoordinator())
        assert cancelled.status == "cancelled"
    ex, _ = _executor(env)
    async with env.write() as u:
        run = await runs_uc.start_run(u, s.act_id)
    await ex.execute(run.id)
    async with env.write() as u:
        await acts_uc.redo(u, s.act_id)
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
