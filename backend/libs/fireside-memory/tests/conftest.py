"""memory 测试夹具：确定性替身（原文拼接蒸馏 / "【我·{name}】"独白 / 首句压缩）与剧本搭建助手。"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest
from fireside_channel.application import channels as ch
from fireside_channel.application import events as ev
from fireside_channel.domain.model import Author, Content
from fireside_llm import CallContext
from fireside_rehearsal.application.cast import RepoCastProvider, RepoEntityProbe
from fireside_rehearsal.domain.model import ActRecord, Direction
from fireside_store.orm.transaction import transaction_scope
from fireside_store.repos.caches import SqlCacheStore
from fireside_store.testing import Env, make_env
from fireside_timeline.application import service as tl
from fireside_world.application import entities, worlds
from fireside_world.domain.model import ProfilePatch

from fireside_memory import Budget, HydrationService, MemoryConfig


class CountingDistiller:
    prompt_version = "t1"

    def __init__(self) -> None:
        self.calls = 0

    def model_for(self, attribution):
        return "test-distill"

    async def distill(self, segment, attribution):
        self.calls += 1
        return "".join(e.text for e in segment.events)  # 原文拼接


class CountingMonologuer:
    prompt_version = "t1"

    def __init__(self) -> None:
        self.calls = 0

    def model_for(self, attribution):
        return "test-mono"

    async def rewrite(self, distilled, profile, attribution):
        self.calls += 1
        return f"【我·{profile.name}】" + distilled


class FirstSentenceCompactor:
    prompt_version = "t1"

    def __init__(self) -> None:
        self.calls = 0

    def model_for(self, attribution):
        return "test-compact"

    async def compact(self, blocks, profile, attribution):
        self.calls += 1
        return "".join(b.split("。")[0][:12] for b in blocks)


class Exploding:
    prompt_version = "t1"

    def model_for(self, attribution):
        return "test-x"

    async def distill(self, *a, **k):
        raise AssertionError("model call forbidden")

    rewrite = distill
    compact = distill


class CharCounter:
    def count(self, text, model_id):
        return len(text)


ATTR = CallContext(run_id="run_test")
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
        SqlCacheStore(transaction_scope),
        config=config or MemoryConfig(),
        distiller=d.distiller,
        monologuer=d.monologuer,
        compactor=d.compactor,
        token_counter=CharCounter(),
    )
    return svc, d


@dataclass
class Story:
    env: Env
    world_id: str
    channel_id: str
    branch_id: str
    driver: str
    seats: dict[str, str]  # 名字 → seat
    ents: dict[str, str]

    @property
    def repos(self):
        return self.env.repos

    async def open_act(self, present: list[str] | None = None, branch_id: str | None = None) -> str:
        async with self.env.write() as r:
            a = await tl.open_draft(r, branch_id or self.branch_id)
            ids = [self.seats[n] for n in (present or list(self.seats))]
            await r.act_records.save(
                ActRecord(act_id=a.id, direction=Direction(text="继续"), present_seat_ids=tuple(ids))
            )
        return a.id

    async def say(self, act_id: str, who: str, text: str, sub: str | None = None, kind: str = "speech") -> str:
        async with self.env.write() as r:
            e = await ev.append_event(
                r,
                RepoCastProvider(r),
                channel_id=self.channel_id,
                act_id=act_id,
                kind=kind,
                author=Author.seat(self.seats[who]),
                content=Content(text=text),
                sub_channel_id=sub,
            )
        return e.id

    async def private(self, act_id: str, members: list[str]) -> str:
        async with self.env.write() as r:
            s = await ev.open_sub_channel(
                r,
                RepoCastProvider(r),
                channel_id=self.channel_id,
                act_id=act_id,
                kind="private",
                member_seat_ids=[self.seats[m] for m in members],
            )
        return s.id

    async def direct(self, act_id: str, who: str, text: str) -> str:
        async with self.env.write() as r:
            s = await ev.ensure_sub_channel(
                r,
                RepoCastProvider(r),
                channel_id=self.channel_id,
                act_id=act_id,
                kind="director",
                member_seat_ids=[self.driver, self.seats[who]],
            )
            await ev.append_event(
                r,
                RepoCastProvider(r),
                channel_id=self.channel_id,
                act_id=act_id,
                kind="direction_note",
                author=Author.driver(),
                content=Content(text=text),
                sub_channel_id=s.id,
            )
        return s.id

    async def commit(self, act_id: str) -> None:
        async with self.env.write() as r:
            await ev.close_all_open_sub_channels(r, RepoCastProvider(r), RepoEntityProbe(r), act_id)
            await tl.commit_apply(r, act_id)

    async def branch_from(self, act_id: str) -> str:
        async with self.env.write() as r:
            b = await tl.branch_from(r, act_id, force=True)
        return b.id


async def build_story(env: Env, names: list[str], profiles: dict[str, ProfilePatch] | None = None) -> Story:
    async with env.write() as r:
        w = await worlds.create_world(r, name="雾港", description="测试")
        ents = {}
        for n in names:
            prof = (profiles or {}).get(n) or ProfilePatch(persona="测试人物", motivation=f"{n}想弄清真相")
            ents[n] = (await entities.create_entity(r, w.id, kind="character", name=n, profile=prof)).id
        c = await ch.create_channel(
            r,
            RepoEntityProbe(r),
            world_id=w.id,
            title="测试剧本",
            preset="screenwriter",
            seats=[ch.SeatSpec(entity_id=ents[n]) for n in names],
        )
        t = await tl.ensure_timeline(r, c.id)
    async with env.read() as r:
        by_ent = {s.entity_id: s.id for s in await r.seats.by_channel(c.id) if s.entity_id}
        driver = (await r.seats.driver_seat(c.id)).id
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
async def env(tmp_path):
    e = await make_env(tmp_path)
    yield e
    await e.db.dispose()


@pytest.fixture
def story_factory(env):
    async def _make(names: list[str], profiles: dict[str, ProfilePatch] | None = None) -> Story:
        return await build_story(env, names, profiles)

    return _make


@pytest.fixture
def helpers():
    return SimpleNamespace(
        make_service=make_service, Doubles=Doubles, ATTR=ATTR, BIG=BIG, Exploding=Exploding, CharCounter=CharCounter
    )
