"""export 测试共用：在 store 的灰港种子上演两幕并定稿。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fireside_channel.application.events import append_event, close_sub_channel, open_sub_channel
from fireside_channel.domain.model import Author, Content
from fireside_rehearsal.application.cast import UowCastProvider, UowEntityProbe
from fireside_rehearsal.domain.model import Achievement, ActRecord, Deviation, Direction, Summary, Usage
from fireside_store.files.artifacts import LocalArtifactStore
from fireside_store.testing import make_env, seed
from fireside_timeline.application import service as tl
from fireside_timeline.domain.model import Scene
from fireside_world.application import facts
from fireside_world.domain.model import FactDraft, Provenance


@dataclass
class Played:
    env: Any
    sd: Any
    act1: str
    act2: str
    channel_fact: str
    events: dict[str, str]


def play(env: Any = None) -> Played:
    env = env or make_env()
    sd = seed(env)
    ev: dict[str, str] = {}
    with env.uow() as u:
        cp, probe = UowCastProvider(u), UowEntityProbe(u)
        u.acts.update_draft_meta(
            sd.act_id, title="档案房的邻居", scene=Scene(time="夜", place="城南酒馆", setting="int")
        )
        kw = {"channel_id": sd.channel_id, "act_id": sd.act_id}
        ev["narr"] = append_event(
            u,
            cp,
            kind="narration",
            author=Author.driver(),
            content=Content(text="雾从海上漫进来，酒馆里只剩三个人。"),
            **kw,
        ).id
        ev["speech"] = append_event(
            u,
            cp,
            kind="speech",
            author=Author.seat(sd.seat_ids["张三"]),
            content=Content(text="今晚的茶有点苦。"),
            **kw,
        ).id
        ev["action"] = append_event(
            u,
            cp,
            kind="action",
            author=Author.seat(sd.seat_ids["李四"]),
            content=Content(text="把杯子推到一边。"),
            **kw,
        ).id
        sub = open_sub_channel(u, cp, kind="private", member_seat_ids=[sd.seat_ids["李四"], sd.seat_ids["周衡"]], **kw)
        ev["private"] = append_event(
            u,
            cp,
            kind="speech",
            author=Author.seat(sd.seat_ids["李四"]),
            content=Content(text="名单在你手里？"),
            sub_channel_id=sub.id,
            **kw,
        ).id
        _, summ = close_sub_channel(u, cp, probe, sub.id, action_phrase="低声交谈了片刻")
        ev["degraded"] = summ.id  # type: ignore[union-attr]
        d = open_sub_channel(u, cp, kind="director", member_seat_ids=[sd.seat_ids["张三"]], **kw)
        ev["director"] = append_event(
            u,
            cp,
            kind="direction_note",
            author=Author.driver(),
            content=Content(text="张三先别把话挑明。"),
            sub_channel_id=d.id,
            **kw,
        ).id
        close_sub_channel(u, cp, probe, d.id)
        cf = facts.create_fact(
            u,
            FactDraft(
                world_id=sd.world_id,
                layer="channel",
                channel_id=sd.channel_id,
                born_act_id=sd.act_id,
                statement="张三怀疑周衡",
                provenance=Provenance(kind="driver", author_role="driver"),
            ),
        )
        facts.terminate_fact(u, sd.fact_ids["位置"], act_id=sd.act_id, cause="event", cause_ref=ev["action"])
        u.act_records.save(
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
        tl.commit_apply(u, sd.act_id)
        u.commit()
    with env.uow() as u:
        cp = UowCastProvider(u)
        a2 = tl.open_draft(u, sd.branch_id, title="清晨")
        u.act_records.save(
            ActRecord(act_id=a2.id, direction=Direction(text="周衡离开灰港"), present_seat_ids=(sd.seat_ids["周衡"],))
        )
        ev["act2"] = append_event(
            u,
            cp,
            channel_id=sd.channel_id,
            act_id=a2.id,
            kind="action",
            author=Author.seat(sd.seat_ids["周衡"]),
            content=Content(text="收拾行李。"),
        ).id
        facts.terminate_fact(u, sd.fact_ids["宿敌"], act_id=a2.id, cause="resolution")
        tl.commit_apply(u, a2.id)
        u.commit()
    return Played(env=env, sd=sd, act1=sd.act_id, act2=a2.id, channel_fact=cf.id, events=ev)


def artifacts(tmp_path: Any) -> LocalArtifactStore:
    return LocalArtifactStore(tmp_path / "exports")


class CountingGateway:
    """§5.1 Gateway.call 的最小替身：记录 purpose 与次数；可设为调用即失败。"""

    def __init__(self, *, fail: bool = False, mutate: Any = None) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.fail = fail
        self.mutate = mutate

    def call(self, purpose, messages, *, ctx, output_schema=None, **kw):  # noqa: ANN001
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
def played() -> Played:
    return play()


@pytest.fixture
def store(tmp_path: Any) -> LocalArtifactStore:
    return artifacts(tmp_path)


@pytest.fixture
def gateway_cls() -> type[CountingGateway]:
    return CountingGateway
