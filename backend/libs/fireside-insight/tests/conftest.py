"""insight 测试夹具：一个可推进多幕、可分岔、可写结构化事件与出生于某幕的设定的小剧本。"""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from fireside_channel.application import channels as ch
from fireside_channel.application import events as ev
from fireside_channel.domain.model import Author, Content
from fireside_kernel.triple import Triple
from fireside_rehearsal.application.cast import UowCastProvider, UowEntityProbe
from fireside_rehearsal.domain.model import ActRecord, Direction
from fireside_store.testing import make_env
from fireside_timeline.application import service as tl
from fireside_world.application import entities, facts, worlds
from fireside_world.domain.model import FactDraft, Provenance

FILLER = "雾很大，港口一片安静。"


@dataclass
class Play:
    env: object
    world_id: str
    channel_id: str
    branch_id: str
    driver: str
    seats: dict[str, str]
    ents: dict[str, str]

    # ---------------------------------------------------------------- 幕
    def open_act(self, present: list[str] | None = None, direction: str = "继续", branch_id: str | None = None) -> str:
        with self.env.uow() as u:
            a = tl.open_draft(u, branch_id or self.branch_id)
            ids = [self.seats[n] for n in (present if present is not None else list(self.seats))]
            u.act_records.save(ActRecord(act_id=a.id, direction=Direction(text=direction), present_seat_ids=tuple(ids)))
            u.commit()
        return a.id

    def set_act(self, act_id: str, *, present: list[str] | None = None, direction: str | None = None) -> None:
        with self.env.uow() as u:
            rec = u.act_records.get(act_id)
            from dataclasses import replace

            if present is not None:
                rec = replace(rec, present_seat_ids=tuple(self.seats[n] for n in present))
            if direction is not None:
                rec = replace(rec, direction=Direction(text=direction))
            u.act_records.save(rec)
            u.commit()

    def narrate(self, act_id: str, text: str, structured: Triple | None = None) -> str:
        with self.env.uow() as u:
            e = ev.append_event(
                u,
                UowCastProvider(u),
                channel_id=self.channel_id,
                act_id=act_id,
                kind="narration",
                author=Author.driver(),
                content=Content(text=text, structured=structured),
            )
            u.commit()
        return e.id

    def say(
        self,
        act_id: str,
        who: str,
        text: str,
        structured: Triple | None = None,
        kind: str = "speech",
        sub: str | None = None,
    ) -> str:
        with self.env.uow() as u:
            e = ev.append_event(
                u,
                UowCastProvider(u),
                channel_id=self.channel_id,
                act_id=act_id,
                kind=kind,
                author=Author.seat(self.seats[who]),
                content=Content(text=text, structured=structured),
                sub_channel_id=sub,
            )
            u.commit()
        return e.id

    def commit(self, act_id: str) -> None:
        with self.env.uow() as u:
            ev.close_all_open_sub_channels(u, UowCastProvider(u), UowEntityProbe(u), act_id)
            tl.commit_apply(u, act_id)
            u.commit()

    def advance(self, n: int, *, branch_id: str | None = None, text: str = FILLER) -> list[str]:
        out = []
        for _ in range(n):
            a = self.open_act(branch_id=branch_id)
            self.narrate(a, text)
            self.commit(a)
            out.append(a)
        return out

    def branch_from(self, act_id: str) -> str:
        with self.env.uow() as u:
            b = tl.branch_from(u, act_id, force=True)
            u.commit()
        return b.id

    def tip(self, branch_id: str) -> str:
        with self.env.uow(readonly=True) as u:
            return u.branches.get(branch_id).tip_act_id

    # ---------------------------------------------------------------- 设定
    def world_fact(self, statement: str, structured: Triple | None = None) -> str:
        with self.env.uow() as u:
            f = facts.create_handwritten_fact(u, self.world_id, statement=statement, structured=structured)
            u.commit()
        return f.id

    def act_fact(
        self, act_id: str, statement: str, structured: Triple | None = None, source_event_ids: tuple[str, ...] = ()
    ) -> str:
        with self.env.uow() as u:
            f = facts.create_fact(
                u,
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
            u.commit()
        return f.id


def build_play(*, preset: str = "screenwriter", aliases: dict[str, list[str]] | None = None) -> Play:
    env = make_env()
    al = aliases or {}
    with env.uow() as u:
        w = worlds.create_world(u, name="灰港", description="测试")
        ents = {}
        for n in ("张三", "李四", "周衡"):
            ents[n] = entities.create_entity(
                u, w.id, kind="character", name=n, aliases=al.get(n, []), profile={"persona": "测试"}
            ).id
        ents["钥匙"] = entities.create_entity(u, w.id, kind="item", name="黄铜钥匙", aliases=al.get("钥匙", [])).id
        ents["酒馆"] = entities.create_entity(u, w.id, kind="place", name="城南酒馆").id
        c = ch.create_channel(
            u,
            UowEntityProbe(u),
            world_id=w.id,
            title="长夜的信",
            preset=preset,
            seats=[ch.SeatSpec(entity_id=ents[n]) for n in ("张三", "李四", "周衡")],
        )
        t = tl.ensure_timeline(u, c.id)
        u.commit()
    with env.uow() as u:
        by_ent = {s.entity_id: s.id for s in u.seats.by_channel(c.id) if s.entity_id}
        driver = u.seats.driver_seat(c.id).id
    return Play(
        env=env,
        world_id=w.id,
        channel_id=c.id,
        branch_id=t.canon_branch_id,
        driver=driver,
        seats={n: by_ent[ents[n]] for n in ("张三", "李四", "周衡")},
        ents=ents,
    )


@pytest.fixture
def play_factory():
    return build_play
