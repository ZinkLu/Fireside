"""insight 测试夹具：一个可推进多幕、可分岔、可写结构化事件与出生于某幕的设定的小剧本。"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from pathlib import Path

import pytest
from fireside_channel.application.channels import ChannelService, SeatSpec
from fireside_channel.application.events import ChannelEventService
from fireside_channel.domain.model import Author, Content
from fireside_kernel.triple import Triple
from fireside_rehearsal.application.cast import RepoCastProvider, RepoEntityProbe
from fireside_rehearsal.domain.model import ActRecord, Direction
from fireside_store.orm.transaction import transaction_scope
from fireside_store.testing import Env, make_env
from fireside_timeline.application.service import TimelineService
from fireside_world.application import EntityService, FactService, WorldService
from fireside_world.domain.model import FactDraft, ProfilePatch, Provenance

logger = logging.getLogger(__name__)

FILLER = "雾很大，港口一片安静。"


class StandaloneCache:
    """``DerivedCache`` 的独立短事务实现（与 ``fireside_memory.CacheStore`` 同形）：只读路径也能写回观测结果。"""

    def __init__(self, env: Env) -> None:
        self.env = env

    async def get(self, key: str) -> str | None:
        return await self.env.repos.derived_cache.get(key)

    async def put(self, key: str, value: str, act_id: str | None = None) -> None:
        async with transaction_scope():
            await self.env.repos.derived_cache.put(key, value, act_id)


@dataclass
class Play:
    env: Env
    world_id: str
    channel_id: str
    branch_id: str
    driver: str
    seats: dict[str, str]
    ents: dict[str, str]

    def cache(self) -> StandaloneCache:
        return StandaloneCache(self.env)

    # ---------------------------------------------------------------- 幕
    async def open_act(
        self, present: list[str] | None = None, direction: str = "继续", branch_id: str | None = None
    ) -> str:
        async with self.env.write() as u:
            a = await (await self.env.load(TimelineService)).open_draft(branch_id or self.branch_id)
            ids = [self.seats[n] for n in (present if present is not None else list(self.seats))]
            await u.act_records.save(
                ActRecord(act_id=a.id, direction=Direction(text=direction), present_seat_ids=tuple(ids))
            )
        return a.id

    async def set_act(self, act_id: str, *, present: list[str] | None = None, direction: str | None = None) -> None:
        async with self.env.write() as u:
            rec = await u.act_records.get(act_id)
            assert rec is not None
            if present is not None:
                rec = replace(rec, present_seat_ids=tuple(self.seats[n] for n in present))
            if direction is not None:
                rec = replace(rec, direction=Direction(text=direction))
            await u.act_records.save(rec)

    async def narrate(self, act_id: str, text: str, structured: Triple | None = None) -> str:
        async with self.env.write() as u:
            e = await (await self.env.load(ChannelEventService)).append_event(
                await self.env.load(RepoCastProvider),
                channel_id=self.channel_id,
                act_id=act_id,
                kind="narration",
                author=Author.driver(),
                content=Content(text=text, structured=structured),
            )
        return e.id

    async def say(
        self,
        act_id: str,
        who: str,
        text: str,
        structured: Triple | None = None,
        kind: str = "speech",
        sub: str | None = None,
    ) -> str:
        async with self.env.write() as u:
            e = await (await self.env.load(ChannelEventService)).append_event(
                await self.env.load(RepoCastProvider),
                channel_id=self.channel_id,
                act_id=act_id,
                kind=kind,
                author=Author.seat(self.seats[who]),
                content=Content(text=text, structured=structured),
                sub_channel_id=sub,
            )
        return e.id

    async def commit(self, act_id: str) -> None:
        async with self.env.write() as u:
            await (await self.env.load(ChannelEventService)).close_all_open_sub_channels(
                await self.env.load(RepoCastProvider), await self.env.load(RepoEntityProbe), act_id
            )
            await (await self.env.load(TimelineService)).commit_apply(act_id)

    async def advance(self, n: int, *, branch_id: str | None = None, text: str = FILLER) -> list[str]:
        out = []
        for _ in range(n):
            a = await self.open_act(branch_id=branch_id)
            await self.narrate(a, text)
            await self.commit(a)
            out.append(a)
        return out

    async def branch_from(self, act_id: str) -> str:
        async with self.env.write() as u:
            b = await (await self.env.load(TimelineService)).branch_from(act_id, force=True)
        return b.id

    async def tip(self, branch_id: str) -> str:
        b = await self.env.repos.branches.get(branch_id)
        assert b is not None and b.tip_act_id
        return b.tip_act_id

    # ---------------------------------------------------------------- 设定
    async def world_fact(self, statement: str, structured: Triple | None = None) -> str:
        async with self.env.write() as u:
            f = await (await self.env.load(FactService)).create_handwritten_fact(
                self.world_id, statement=statement, structured=structured
            )
        return f.id

    async def act_fact(
        self, act_id: str, statement: str, structured: Triple | None = None, source_event_ids: tuple[str, ...] = ()
    ) -> str:
        async with self.env.write() as u:
            f = await (await self.env.load(FactService)).create_fact(
                FactDraft(
                    world_id=self.world_id,
                    layer="channel",
                    channel_id=self.channel_id,
                    born_act_id=act_id,
                    statement=statement,
                    structured=structured,
                    provenance=Provenance(kind="driver", author_role="driver", source_event_ids=source_event_ids),
                ),
            )
        return f.id


async def build_play(
    tmp_path: Path, *, preset: str = "screenwriter", aliases: dict[str, list[str]] | None = None
) -> Play:
    env = await make_env(tmp_path)
    al = aliases or {}
    async with env.write() as u:
        w = await (await env.load(WorldService)).create_world(name="灰港", description="测试")
        ents: dict[str, str] = {}
        for n in ("张三", "李四", "周衡"):
            ents[n] = (
                await (await env.load(EntityService)).create_entity(
                    w.id, kind="character", name=n, aliases=al.get(n, []), profile=ProfilePatch(persona="测试")
                )
            ).id
        ents["钥匙"] = (
            await (await env.load(EntityService)).create_entity(
                w.id, kind="item", name="黄铜钥匙", aliases=al.get("钥匙", [])
            )
        ).id
        ents["酒馆"] = (await (await env.load(EntityService)).create_entity(w.id, kind="place", name="城南酒馆")).id
        c = await (await env.load(ChannelService)).create_channel(
            await env.load(RepoEntityProbe),
            world_id=w.id,
            title="长夜的信",
            preset=preset,
            seats=[SeatSpec(entity_id=ents[n]) for n in ("张三", "李四", "周衡")],
        )
        t = await (await env.load(TimelineService)).ensure_timeline(c.id)
    async with env.read() as u:
        by_ent = {s.entity_id: s.id for s in await u.seats.by_channel(c.id) if s.entity_id}
        driver = (await u.seats.driver_seat(c.id)).id
    logger.debug("play built world=%s channel=%s", w.id, c.id)
    return Play(
        env=env,
        world_id=w.id,
        channel_id=c.id,
        branch_id=t.canon_branch_id,
        driver=driver,
        seats={n: by_ent[ents[n]] for n in ("张三", "李四", "周衡")},
        ents=ents,
    )


PlayFactory = Callable[..., Awaitable[Play]]


@pytest.fixture
def play_factory(tmp_path: Path) -> PlayFactory:
    counter = iter(range(1_000))

    async def make(**kw: object) -> Play:
        d = tmp_path / f"play{next(counter)}"
        d.mkdir()
        return await build_play(d, **kw)  # type: ignore[arg-type]

    return make
