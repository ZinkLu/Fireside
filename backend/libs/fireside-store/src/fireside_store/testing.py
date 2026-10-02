"""测试夹具：内存库 + 一个"灰港"小世界 + 一部剧本 + 首幕草稿。各包测试共享，避免各写一套种子。"""

from __future__ import annotations

from dataclasses import dataclass, field

from fireside_channel.application import channels as ch
from fireside_kernel.clock import FrozenClock
from fireside_kernel.events import DomainEvent
from fireside_kernel.triple import Triple
from fireside_rehearsal.application.cast import UowCastProvider, UowEntityProbe
from fireside_rehearsal.domain.model import ActRecord, Direction
from fireside_timeline.application import service as tl
from fireside_world.application import entities, facts, worlds
from fireside_world.domain.model import Knowledge

from fireside_store.db import Database
from fireside_store.uow import UnitOfWorkFactory


@dataclass
class Env:
    db: Database
    uow: UnitOfWorkFactory
    clock: FrozenClock
    events: list[DomainEvent] = field(default_factory=list)


def make_env() -> Env:
    db = Database(":memory:")
    db.migrate()
    clock = FrozenClock()
    f = UnitOfWorkFactory(db, clock=clock)
    env = Env(db=db, uow=f, clock=clock)
    f.bus.subscribe(DomainEvent, env.events.append)
    return env


@dataclass
class Seeded:
    world_id: str
    channel_id: str
    branch_id: str
    act_id: str
    driver_seat_id: str
    entity_ids: dict[str, str]  # 名字 → entity id
    seat_ids: dict[str, str]  # 名字 → seat id
    fact_ids: dict[str, str]


def seed(env: Env, *, preset: str = "screenwriter", open_act: bool = True) -> Seeded:
    """世界：张三 / 李四 / 周衡 + 酒馆 + 钥匙；宿敌关系、秘密、钥匙归属；剧本三席位，首幕草稿（全员在场）。"""
    with env.uow() as u:
        w = worlds.create_world(u, name="灰港", description="雾中的港口小城")
        ids: dict[str, str] = {}
        for name, persona in (("张三", "寡言，认死理"), ("李四", "圆滑"), ("周衡", "城府深")):
            ids[name] = entities.create_entity(
                u, w.id, kind="character", name=name, profile={"persona": persona, "motivation": "找到真相"}
            ).id
        ids["酒馆"] = entities.create_entity(u, w.id, kind="place", name="城南酒馆").id
        ids["钥匙"] = entities.create_entity(u, w.id, kind="item", name="黄铜钥匙").id
        fids = {
            "宿敌": facts.create_handwritten_fact(
                u,
                w.id,
                statement="周衡与李四是宿敌",
                structured=Triple(subject=ids["周衡"], predicate="hostile_to", object=ids["李四"]),
            ).id,
            "名单": facts.create_handwritten_fact(
                u,
                w.id,
                statement="周衡是签字人之一",
                knowledge=Knowledge(scope="secret", known_by=(ids["周衡"],)),
            ).id,
            "钥匙": facts.create_handwritten_fact(
                u,
                w.id,
                statement="张三有一把黄铜钥匙",
                structured=Triple(subject=ids["张三"], predicate="owns", object=ids["钥匙"]),
            ).id,
            "位置": facts.create_handwritten_fact(
                u,
                w.id,
                statement="李四在城南酒馆",
                structured=Triple(subject=ids["李四"], predicate="located_in", object=ids["酒馆"]),
            ).id,
        }
        c = ch.create_channel(
            u,
            UowEntityProbe(u),
            world_id=w.id,
            title="长夜的信",
            preset=preset,
            seats=[ch.SeatSpec(entity_id=ids[n]) for n in ("张三", "李四", "周衡")],
        )
        t = tl.ensure_timeline(u, c.id)
        u.commit()
    with env.uow() as u:
        seats = {s.entity_id: s.id for s in u.seats.by_channel(c.id) if s.entity_id}
        seat_ids = {n: seats[ids[n]] for n in ("张三", "李四", "周衡")}
        driver = u.seats.driver_seat(c.id).id
        act_id = ""
        if open_act:
            act = tl.open_draft(u, t.canon_branch_id)
            u.act_records.save(
                ActRecord(
                    act_id=act.id,
                    direction=Direction(text="让张三察觉周衡在说谎"),
                    present_seat_ids=tuple(seat_ids.values()),
                )
            )
            act_id = act.id
        u.commit()
    return Seeded(
        world_id=w.id,
        channel_id=c.id,
        branch_id=t.canon_branch_id,
        act_id=act_id,  # type: ignore[arg-type]
        driver_seat_id=driver,
        entity_ids=ids,
        seat_ids=seat_ids,
        fact_ids=fids,
    )


__all__ = ["Env", "Seeded", "UowCastProvider", "UowEntityProbe", "make_env", "seed"]
