"""memory 测试夹具：确定性替身（原文拼接蒸馏 / "【我·{name}】"独白 / 首句压缩）与剧本搭建助手。"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest
from fireside_channel.application import channels as ch
from fireside_channel.application import events as ev
from fireside_channel.domain.model import Author, Content
from fireside_rehearsal.application.cast import UowCastProvider, UowEntityProbe
from fireside_rehearsal.domain.model import ActRecord, Direction
from fireside_store.repos.caches import SqliteCacheStore
from fireside_store.testing import make_env
from fireside_timeline.application import service as tl
from fireside_world.application import entities, worlds

from fireside_memory import Budget, HydrationService, MemoryConfig


class CountingDistiller:
    prompt_version = "t1"

    def __init__(self) -> None:
        self.calls = 0

    def model_for(self, attribution):
        return "test-distill"

    def distill(self, segment, attribution):
        self.calls += 1
        return "".join(e.text for e in segment.events)  # 原文拼接


class CountingMonologuer:
    prompt_version = "t1"

    def __init__(self) -> None:
        self.calls = 0

    def model_for(self, attribution):
        return "test-mono"

    def rewrite(self, distilled, profile, attribution):
        self.calls += 1
        return f"【我·{profile.name}】" + distilled


class FirstSentenceCompactor:
    prompt_version = "t1"

    def __init__(self) -> None:
        self.calls = 0

    def model_for(self, attribution):
        return "test-compact"

    def compact(self, blocks, profile, attribution):
        self.calls += 1
        return "".join(b.split("。")[0][:12] for b in blocks)


class Exploding:
    prompt_version = "t1"

    def model_for(self, attribution):
        return "test-x"

    def distill(self, *a, **k):
        raise AssertionError("model call forbidden")

    rewrite = distill
    compact = distill


class CharCounter:
    def count(self, text, model_id):
        return len(text)


ATTR = SimpleNamespace(run_id="run_test", channel_id=None)
BIG = Budget(model_id="test", context_window=1_000_000, reserve_for_output=0)


@dataclass
class Doubles:
    distiller: CountingDistiller = field(default_factory=CountingDistiller)
    monologuer: CountingMonologuer = field(default_factory=CountingMonologuer)
    compactor: FirstSentenceCompactor = field(default_factory=FirstSentenceCompactor)


def make_service(env, doubles: Doubles | None = None, config: MemoryConfig | None = None):
    d = doubles or Doubles()
    svc = HydrationService(
        None,
        SqliteCacheStore(env.uow),
        config=config or MemoryConfig(),
        distiller=d.distiller,
        monologuer=d.monologuer,
        compactor=d.compactor,
        token_counter=CharCounter(),
    )
    return svc, d


@dataclass
class Story:
    env: object
    world_id: str
    channel_id: str
    branch_id: str
    driver: str
    seats: dict[str, str]  # 名字 → seat
    ents: dict[str, str]

    def open_act(self, present: list[str] | None = None, branch_id: str | None = None) -> str:
        with self.env.uow() as u:
            a = tl.open_draft(u, branch_id or self.branch_id)
            ids = [self.seats[n] for n in (present or list(self.seats))]
            u.act_records.save(ActRecord(act_id=a.id, direction=Direction(text="继续"), present_seat_ids=tuple(ids)))
            u.commit()
        return a.id

    def say(self, act_id: str, who: str, text: str, sub: str | None = None, kind: str = "speech") -> str:
        with self.env.uow() as u:
            e = ev.append_event(
                u,
                UowCastProvider(u),
                channel_id=self.channel_id,
                act_id=act_id,
                kind=kind,
                author=Author.seat(self.seats[who]),
                content=Content(text=text),
                sub_channel_id=sub,
            )
            u.commit()
        return e.id

    def private(self, act_id: str, members: list[str]) -> str:
        with self.env.uow() as u:
            s = ev.open_sub_channel(
                u,
                UowCastProvider(u),
                channel_id=self.channel_id,
                act_id=act_id,
                kind="private",
                member_seat_ids=[self.seats[m] for m in members],
            )
            u.commit()
        return s.id

    def direct(self, act_id: str, who: str, text: str) -> str:
        with self.env.uow() as u:
            s = ev.ensure_sub_channel(
                u,
                UowCastProvider(u),
                channel_id=self.channel_id,
                act_id=act_id,
                kind="director",
                member_seat_ids=[self.driver, self.seats[who]],
            )
            ev.append_event(
                u,
                UowCastProvider(u),
                channel_id=self.channel_id,
                act_id=act_id,
                kind="direction_note",
                author=Author.driver(),
                content=Content(text=text),
                sub_channel_id=s.id,
            )
            u.commit()
        return s.id

    def commit(self, act_id: str) -> None:
        with self.env.uow() as u:
            ev.close_all_open_sub_channels(u, UowCastProvider(u), UowEntityProbe(u), act_id)
            tl.commit_apply(u, act_id)
            u.commit()

    def branch_from(self, act_id: str) -> str:
        with self.env.uow() as u:
            b = tl.branch_from(u, act_id, force=True)
            u.commit()
        return b.id


def build_story(names: list[str], profiles: dict[str, dict] | None = None) -> Story:
    env = make_env()
    with env.uow() as u:
        w = worlds.create_world(u, name="雾港", description="测试")
        ents = {}
        for n in names:
            prof = {"persona": "测试人物", "motivation": f"{n}想弄清真相"}
            prof.update((profiles or {}).get(n, {}))
            ents[n] = entities.create_entity(u, w.id, kind="character", name=n, profile=prof).id
        c = ch.create_channel(
            u,
            UowEntityProbe(u),
            world_id=w.id,
            title="测试剧本",
            preset="screenwriter",
            seats=[ch.SeatSpec(entity_id=ents[n]) for n in names],
        )
        t = tl.ensure_timeline(u, c.id)
        u.commit()
    with env.uow() as u:
        by_ent = {s.entity_id: s.id for s in u.seats.by_channel(c.id) if s.entity_id}
        driver = u.seats.driver_seat(c.id).id
    return Story(
        env=env,
        world_id=w.id,
        channel_id=c.id,
        branch_id=t.canon_branch_id,
        driver=driver,
        seats={n: by_ent[ents[n]] for n in names},
        ents=ents,
    )


@pytest.fixture
def story_factory():
    return build_story


@pytest.fixture
def helpers():
    return SimpleNamespace(
        make_service=make_service, Doubles=Doubles, ATTR=ATTR, BIG=BIG, Exploding=Exploding, CharCounter=CharCounter
    )
