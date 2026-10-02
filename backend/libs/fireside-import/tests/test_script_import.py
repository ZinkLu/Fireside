"""T-IMP-14（P2）：剧本导入——幕数 = 场数；密谈进私下场次且受众正确；自检。"""

from __future__ import annotations

from fireside_store.orm.transaction import transaction_scope

from fireside_rehearsal.application.cast import RepoCastProvider, RepoEntityProbe
from fireside_rehearsal.domain.model import ActRecord, Direction
from fireside_store.testing import make_env

from fireside_import import (
    SceneExtraction,
    ScriptImporter,
    accept_items,
    continue_import,
    get_import,
    split_scenes_by_rules,
)

SCRIPT = """第一场 酒馆
张三：今晚的茶有点苦。
李四：你知道名单的事吗？

第二场 后巷（密谈）
周衡对李四低声说：名单在我手里。

第三场 码头
张三：原来名单在周衡手里！
"""


class Writer:
    def __init__(self, repos):
        self.repos = repos

    async def write(self, act_id, *, direction_text, present_seat_ids):
        await self.repos.act_records.save(
            ActRecord(
                act_id=act_id,
                kind="rehearsal",
                direction=Direction(text=direction_text, granularity="scene"),
                present_seat_ids=tuple(present_seat_ids),
            )
        )


class SceneFake:
    def __init__(self, leak: bool = False):
        self.leak = leak

    async def split_scenes(self, text):
        return []

    async def extract_scene(self, scene_text, ctx):
        if "酒馆" in ctx.section_path[0]:
            return SceneExtraction.model_validate(
                {
                    "title": "酒馆",
                    "present": ["张三", "李四"],
                    "place": "城南酒馆",
                    "time": "夜",
                    "lines": [
                        {"speaker": "张三", "kind": "speech", "text": "今晚的茶有点苦。"},
                        {"speaker": "李四", "kind": "speech", "text": "你知道名单的事吗？"},
                    ],
                    "reveals": [{"info": "名单在周衡手里", "to": ["张三"], "as_new": False}] if self.leak else [],
                }
            )
        if "后巷" in ctx.section_path[0]:
            return SceneExtraction.model_validate(
                {
                    "title": "后巷",
                    "present": ["周衡", "李四"],
                    "is_private": True,
                    "lines": [
                        {"kind": "narration", "text": "巷子里很暗。"},
                        {"speaker": "周衡", "kind": "speech", "text": "名单在我手里。"},
                    ],
                    "claims": [{"speaker": "周衡", "statement": "李四不会说出去"}],
                    "reveals": [{"info": "名单在周衡手里", "to": ["李四"], "as_new": True}],
                }
            )
        return SceneExtraction.model_validate(
            {
                "title": "码头",
                "present": ["张三"],
                "lines": [{"speaker": "张三", "kind": "speech", "text": "原来名单在周衡手里！"}],
                "narrated_facts": [{"statement": "码头停着三条船"}],
                "reveals": [{"info": "名单在周衡手里", "to": ["张三"], "as_new": True}],
            }
        )


async def _run(env, leak=False):
    imp = ScriptImporter(
        SceneFake(leak),
        record_writer=Writer(env.repos),
        cast_provider=RepoCastProvider(env.repos),
        probe=RepoEntityProbe(env.repos),
    )
    job = await imp.prepare(env.repos, transaction_scope, SCRIPT.encode(), filename="长夜.txt", title="长夜")
    return env, await continue_import(env.repos, transaction_scope, job.id, imp)


async def test_rule_split():
    scenes = split_scenes_by_rules(SCRIPT)
    assert [s.title for s in scenes] == ["第一场 酒馆", "第二场 后巷（密谈）", "第三场 码头"]


async def test_script_import_builds_channel(env):
    env, job = await _run(env)
    assert job.status == "proposed" and job.stats.chunks_done == 3
    async with env.read() as u:
        b = await u.branches.get(job.branch_id)
        acts = list(await u.acts.lineage(b.tip_act_id))
        assert len(acts) == 3 and all(a.status == "committed" for a in acts)
        subs = await u.sub_channels.by_acts([a.id for a in acts])
        assert len(subs) == 1 and subs[0].kind == "private" and subs[0].act_id == acts[1].id
        seats = {s.id: s.entity_id for s in await u.seats.by_channel(job.channel_id)}
        names = {e.id: e.name for e in await u.entities.list(job.world_id)}
        member_names = {names[seats[s]] for s in subs[0].member_seat_ids}
        assert member_names == {"周衡", "李四"}
        evs = await u.events.by_acts([acts[1].id])
        priv = [e for e in evs if e.sub_channel_id == subs[0].id]
        assert priv and all(set(e.audience_seat_ids) == set(subs[0].member_seat_ids) for e in priv)
        assert any(e.kind == "degraded_summary" for e in evs)
        assert job.self_check.unexplained == ()
        items = (await get_import(u, job.id, kind="fact")).items
        assert {i.fact.layer for i in items} == {"channel"}
        claim = next(
            i for i in items if i.fact.structured_by_name and i.fact.structured_by_name.predicate == "believes"
        )
        assert claim.fact.scope == "secret"
    async with env.write() as u:
        await accept_items(u, job.id)
    async with env.read() as u:
        fs = await u.facts.by_world(job.world_id, layer="channel", channel_id=job.channel_id)
        bel = next(f for f in fs if f.structured and f.structured.predicate == "believes")
        assert bel.knowledge.scope == "secret" and len(bel.knowledge.known_by) == 1


async def test_self_check_flags_leak(env):
    _, job = await _run(env, leak=True)
    assert job.self_check.unexplained
