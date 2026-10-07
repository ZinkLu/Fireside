"""测试夹具（CONVENTIONS v2 §6）：临时文件库 + Alembic 迁移 + 灰港小世界 + 一部剧本 + 首幕草稿。

各包测试共享，避免各写一套种子::

    async def test_x(tmp_path):
        env = await make_env(tmp_path)
        s = await seed(env)
        svc = await env.load(SomeService)
        async with transaction_scope():
            await svc.some_use_case(...)
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

from fireside_ioc import ApplicationContainer, BaseService
from fireside_kernel.clock import FrozenClock
from fireside_kernel.events import DomainEvent, InProcessEventBus
from fireside_kernel.ids import ActId, BranchId, ChannelId, EntityId, FactId, SeatId, WorldId
from fireside_kernel.triple import Triple
from fireside_rehearsal.domain.model import ActRecord, Direction
from fireside_world.domain.model import Knowledge, ProfilePatch
from sqlalchemy.exc import SQLAlchemyError

from fireside_store import bindings
from fireside_store.database import Database
from fireside_store.orm.errors import translate_db_error
from fireside_store.orm.session import close_current_session, get_current_session
from fireside_store.orm.transaction import transaction_scope
from fireside_store.repositories import SqlRepositories


@dataclass
class Env:
    db: Database
    repos: SqlRepositories
    clock: FrozenClock
    bus: InProcessEventBus
    container: ApplicationContainer
    events: list[DomainEvent] = field(default_factory=list)

    async def load[S: BaseService](self, cls: type[S]) -> S:
        """从本环境的 IoC 容器取 Service（仓储与内核端口已绑定）。"""
        return await self.container.load(cls)

    @asynccontextmanager
    async def write(self) -> AsyncGenerator[SqlRepositories]:
        """``async with env.write() as repos:`` —— 一个写事务（块结束即提交，异常即回滚）。"""
        async with transaction_scope():
            yield self.repos

    async def sql(self, statement: str, params: tuple[object, ...] = ()) -> None:
        """绕过领域层直接执行一条 SQL（只给"触发器挡得住吗"这类测试用）；异常与仓储一样翻译成 ``DomainError``。"""
        session = get_current_session()
        try:
            conn = await session.connection()
            await conn.exec_driver_sql(statement, params)
        except SQLAlchemyError as exc:
            raise translate_db_error(exc) from exc

    @asynccontextmanager
    async def read(self) -> AsyncGenerator[SqlRepositories]:
        """``async with env.read() as repos:`` —— 只读（不开事务）；退出时关闭会话，下一次读看到最新数据。"""
        try:
            yield self.repos
        finally:
            await close_current_session()


async def make_env(tmp_path: Path, *, name: str = "fireside.db") -> Env:
    db = Database(tmp_path / name)
    await db.migrate()
    clock = FrozenClock()
    bus = InProcessEventBus()
    db.bind(bus=bus, clock=clock)
    repos = SqlRepositories(clock)
    container = ApplicationContainer()
    bindings.install(container, repos)
    env = Env(db=db, repos=repos, clock=clock, bus=bus, container=container)
    bus.subscribe(DomainEvent, env.events.append)
    return env


@dataclass(frozen=True, kw_only=True)
class Seeded:
    world_id: WorldId
    channel_id: ChannelId
    branch_id: BranchId
    act_id: ActId
    driver_seat_id: SeatId
    entity_ids: dict[str, EntityId]  # 名字 → entity id
    seat_ids: dict[str, SeatId]  # 名字 → seat id
    fact_ids: dict[str, FactId]


async def seed(env: Env, *, preset: str = "screenwriter", open_act: bool = True) -> Seeded:
    """世界：张三 / 李四 / 周衡 + 酒馆 + 钥匙；宿敌关系、秘密、钥匙归属；剧本三席位，首幕草稿（全员在场）。"""
    from fireside_channel.application import ChannelService, SeatSpec
    from fireside_rehearsal.application import RepoEntityProbe
    from fireside_timeline.application import TimelineService
    from fireside_world.application import EntityService, FactService, WorldService

    repos = env.repos
    world_svc = await env.load(WorldService)
    entity_svc = await env.load(EntityService)
    fact_svc = await env.load(FactService)
    timeline_svc = await env.load(TimelineService)
    async with transaction_scope():
        w = await world_svc.create_world(name="灰港", description="雾中的港口小城")
        ids: dict[str, EntityId] = {}
        for name, persona in (("张三", "寡言，认死理"), ("李四", "圆滑"), ("周衡", "城府深")):
            e = await entity_svc.create_entity(
                w.id,
                kind="character",
                name=name,
                profile=ProfilePatch(persona=persona, motivation="找到真相"),
            )
            ids[name] = e.id
        ids["酒馆"] = (await entity_svc.create_entity(w.id, kind="place", name="城南酒馆")).id
        ids["钥匙"] = (await entity_svc.create_entity(w.id, kind="item", name="黄铜钥匙")).id
        fids = {
            "宿敌": (
                await fact_svc.create_handwritten_fact(
                    w.id,
                    statement="周衡与李四是宿敌",
                    structured=Triple(subject=ids["周衡"], predicate="hostile_to", object=ids["李四"]),
                )
            ).id,
            "名单": (
                await fact_svc.create_handwritten_fact(
                    w.id,
                    statement="周衡是签字人之一",
                    knowledge=Knowledge(scope="secret", known_by=(ids["周衡"],)),
                )
            ).id,
            "钥匙": (
                await fact_svc.create_handwritten_fact(
                    w.id,
                    statement="张三有一把黄铜钥匙",
                    structured=Triple(subject=ids["张三"], predicate="owns", object=ids["钥匙"]),
                )
            ).id,
            "位置": (
                await fact_svc.create_handwritten_fact(
                    w.id,
                    statement="李四在城南酒馆",
                    structured=Triple(subject=ids["李四"], predicate="located_in", object=ids["酒馆"]),
                )
            ).id,
        }
        c = await (await env.load(ChannelService)).create_channel(
            await env.load(RepoEntityProbe),
            world_id=w.id,
            title="长夜的信",
            preset=preset,
            seats=[SeatSpec(entity_id=ids[n]) for n in ("张三", "李四", "周衡")],
        )
        t = await timeline_svc.ensure_timeline(c.id)
    branch_id = t.canon_branch_id
    if branch_id is None:
        raise RuntimeError("seed: timeline has no canon branch")
    async with transaction_scope():
        seats = {s.entity_id: s.id for s in await repos.seats.by_channel(c.id) if s.entity_id}
        seat_ids = {n: seats[ids[n]] for n in ("张三", "李四", "周衡")}
        driver = (await repos.seats.driver_seat(c.id)).id
        act_id = ActId("")
        if open_act:
            act = await timeline_svc.open_draft(branch_id)
            await repos.act_records.save(
                ActRecord(
                    act_id=act.id,
                    direction=Direction(text="让张三察觉周衡在说谎"),
                    present_seat_ids=tuple(seat_ids.values()),
                )
            )
            act_id = act.id
    return Seeded(
        world_id=w.id,
        channel_id=c.id,
        branch_id=branch_id,
        act_id=act_id,
        driver_seat_id=driver,
        entity_ids=ids,
        seat_ids=seat_ids,
        fact_ids=fids,
    )


__all__ = ["Env", "Seeded", "make_env", "seed"]
