"""export 测试共用：在 store 的灰港种子上演两幕并定稿。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fireside_channel.application import ChannelEventService
from fireside_channel.domain.model import Author, Content
from fireside_export import ArtifactStore, RendererRegistry
from fireside_rehearsal.application.cast import RepoCastProvider, RepoEntityProbe
from fireside_rehearsal.domain.model import Achievement, ActRecord, Deviation, Direction, Summary, Usage
from fireside_store.files.artifacts import LocalArtifactStore
from fireside_store.testing import make_env, seed
from fireside_timeline.application import TimelineService
from fireside_timeline.domain.model import Scene
from fireside_world.application import FactService
from fireside_world.domain.model import FactDraft, Provenance


@dataclass
class Played:
    env: Any
    sd: Any
    act1: str
    act2: str
    channel_fact: str
    events: dict[str, str]


async def play(env: Any) -> Played:
    sd = await seed(env)
    ev: dict[str, str] = {}
    events = await env.load(ChannelEventService)
    facts = await env.load(FactService)
    tl = await env.load(TimelineService)
    cp, probe = await env.load(RepoCastProvider), await env.load(RepoEntityProbe)
    async with env.write() as u:
        await u.acts.update_draft_meta(
            sd.act_id, title="档案房的邻居", scene=Scene(time="夜", place="城南酒馆", setting="int")
        )
        kw = {"channel_id": sd.channel_id, "act_id": sd.act_id}
        ev["narr"] = (
            await events.append_event(
                cp,
                kind="narration",
                author=Author.driver(),
                content=Content(text="雾从海上漫进来，酒馆里只剩三个人。"),
                **kw,
            )
        ).id
        ev["speech"] = (
            await events.append_event(
                cp,
                kind="speech",
                author=Author.seat(sd.seat_ids["张三"]),
                content=Content(text="今晚的茶有点苦。"),
                **kw,
            )
        ).id
        ev["action"] = (
            await events.append_event(
                cp,
                kind="action",
                author=Author.seat(sd.seat_ids["李四"]),
                content=Content(text="把杯子推到一边。"),
                **kw,
            )
        ).id
        sub = await events.open_sub_channel(
            cp, kind="private", member_seat_ids=[sd.seat_ids["李四"], sd.seat_ids["周衡"]], **kw
        )
        ev["private"] = (
            await events.append_event(
                cp,
                kind="speech",
                author=Author.seat(sd.seat_ids["李四"]),
                content=Content(text="名单在你手里？"),
                sub_channel_id=sub.id,
                **kw,
            )
        ).id
        _, summ = await events.close_sub_channel(cp, probe, sub.id, action_phrase="低声交谈了片刻")
        ev["degraded"] = summ.id  # type: ignore[union-attr]
        d = await events.open_sub_channel(cp, kind="director", member_seat_ids=[sd.seat_ids["张三"]], **kw)
        ev["director"] = (
            await events.append_event(
                cp,
                kind="direction_note",
                author=Author.driver(),
                content=Content(text="张三先别把话挑明。"),
                sub_channel_id=d.id,
                **kw,
            )
        ).id
        await events.close_sub_channel(cp, probe, d.id)
        cf = await facts.create_fact(
            FactDraft(
                world_id=sd.world_id,
                layer="channel",
                channel_id=sd.channel_id,
                born_act_id=sd.act_id,
                statement="张三怀疑周衡",
                provenance=Provenance(kind="driver", author_role="driver"),
            ),
        )
        await facts.terminate_fact(sd.fact_ids["位置"], act_id=sd.act_id, cause="event", cause_ref=ev["action"])
        await u.act_records.save(
            ActRecord(
                act_id=sd.act_id,
                direction=Direction(text="让张三察觉周衡在说谎"),
                present_seat_ids=tuple(sd.seat_ids.values()),
                summary=Summary(
                    achievement=(Achievement(goal="张三起疑", status="achieved"),),
                    deviations=(Deviation(kind="within_direction", text="李四提前离席"),),
                ),
                usage=Usage(calls=3, tokens_in=100, tokens_out=50, cost_usd_micros=7),
            )
        )
        await tl.commit_apply(sd.act_id)
    async with env.write() as u:
        a2 = await tl.open_draft(sd.branch_id, title="清晨")
        await u.act_records.save(
            ActRecord(act_id=a2.id, direction=Direction(text="周衡离开灰港"), present_seat_ids=(sd.seat_ids["周衡"],))
        )
        ev["act2"] = (
            await events.append_event(
                cp,
                channel_id=sd.channel_id,
                act_id=a2.id,
                kind="action",
                author=Author.seat(sd.seat_ids["周衡"]),
                content=Content(text="收拾行李。"),
            )
        ).id
        await facts.terminate_fact(sd.fact_ids["宿敌"], act_id=a2.id, cause="resolution")
        await tl.commit_apply(a2.id)
    return Played(env=env, sd=sd, act1=sd.act_id, act2=a2.id, channel_fact=cf.id, events=ev)


def artifacts(tmp_path: Any) -> LocalArtifactStore:
    return LocalArtifactStore(tmp_path / "exports")


class CountingGateway:
    """§5.1 Gateway.call 的最小替身：记录 purpose 与次数；可设为调用即失败。"""

    def __init__(self, *, fail: bool = False, mutate: Any = None) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.fail = fail
        self.mutate = mutate

    async def call(self, purpose, messages, *, ctx, output_schema=None, **kw):  # noqa: ANN001
        self.calls.append((purpose, ctx))
        if self.fail:
            raise AssertionError("model must not be called")
        import json

        payload = json.loads(messages[-1].content)
        for i, b in enumerate(payload["blocks"]):
            b["text"] = self.mutate(i, b) if self.mutate else "润色·" + b["text"]
        return output_schema.model_validate(payload), None


import pytest  # noqa: E402


@pytest.fixture
async def env(tmp_path: Any, store: LocalArtifactStore) -> Any:
    e = await make_env(tmp_path)
    e.container.bind_instance(ArtifactStore, store)
    e.container.bind_instance(RendererRegistry, RendererRegistry.default(load_entry_points=False))
    yield e
    await e.db.dispose()


@pytest.fixture
async def played(env: Any) -> Played:
    return await play(env)


@pytest.fixture
def store(tmp_path: Any) -> LocalArtifactStore:
    return artifacts(tmp_path)


@pytest.fixture
def gateway_cls() -> type[CountingGateway]:
    return CountingGateway
