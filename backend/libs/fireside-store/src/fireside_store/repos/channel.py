"""channel 仓储（ORM）：channels / seats / sub_channels + sub_channel_members / events + event_audience。

可见性（INV-1）只看写入时快照的受众表 ``event_audience``：``visible()`` 用它做连接，不读成员表。
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence

from fireside_channel.domain.model import Channel, Event, Seat, SubChannel, SubChannelKind
from fireside_kernel.errors import NotFound
from fireside_kernel.ids import ActId, ChannelId, EntityId, EventId, RunId, SeatId, SubChannelId, WorldId
from fireside_world.domain.graph import StructuredEventRef
from sqlalchemy import Select, and_, case, delete, exists, func, insert, or_, select, update
from sqlalchemy.sql.elements import ColumnElement

from fireside_store.entities.channel import (
    ChannelEntity,
    EventAudienceEntity,
    EventEntity,
    SeatEntity,
    SubChannelEntity,
    SubChannelMemberEntity,
)
from fireside_store.orm.repository import BaseEntityRepository
from fireside_store.orm.session import get_clock

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------- channels
class SqlChannelRepository(BaseEntityRepository[ChannelEntity]):
    async def get(self, channel_id: ChannelId) -> Channel | None:
        e = await self._get_entity(channel_id)
        return e.to_domain() if e else None

    async def add(self, c: Channel) -> None:
        await self._add_entity(ChannelEntity.from_domain(c))

    async def save(self, c: Channel) -> None:
        await self._execute(
            update(ChannelEntity)
            .where(ChannelEntity.id == c.id)
            .values(
                title=c.title,
                status=c.status,
                permissions=c.permissions,
                settings=c.settings,
                updated_at=c.updated_at,
            )
        )

    async def list(self, *, world_id: WorldId | None = None, include_archived: bool = False) -> list[Channel]:
        stmt = select(ChannelEntity)
        if world_id:
            stmt = stmt.where(ChannelEntity.world_id == world_id)
        if not include_archived:
            stmt = stmt.where(ChannelEntity.status != "archived")
        rows = await self._execute(stmt.order_by(ChannelEntity.updated_at.desc(), ChannelEntity.id.desc()))
        return [c.to_domain() for c in rows.scalars()]

    async def has_channels(self, world_id: WorldId) -> bool:
        return bool((await self._execute(select(exists().where(ChannelEntity.world_id == world_id)))).scalar())


# ---------------------------------------------------------------- seats
class SqlSeatRepository(BaseEntityRepository[SeatEntity]):
    async def _seats(self, stmt: Select[SeatEntity]) -> list[Seat]:
        return [s.to_domain() for s in (await self._execute(stmt)).scalars()]

    async def get(self, seat_id: SeatId) -> Seat | None:
        e = await self._get_entity(seat_id)
        return e.to_domain() if e else None

    async def add(self, s: Seat) -> None:
        await self._add_entity(SeatEntity.from_domain(s, updated_at=get_clock().now()))

    async def save(self, s: Seat) -> None:
        await self._execute(
            update(SeatEntity)
            .where(SeatEntity.id == s.id)
            .values(
                occupant_kind=s.occupant.kind,
                occupant=s.occupant,
                sort_order=s.sort_order,
                updated_at=get_clock().now(),
            )
        )

    async def delete(self, seat_id: SeatId) -> None:
        await self._delete_by_id(seat_id)

    async def by_channel(self, channel_id: ChannelId) -> list[Seat]:
        return await self._seats(
            select(SeatEntity).where(SeatEntity.channel_id == channel_id).order_by(SeatEntity.sort_order, SeatEntity.id)
        )

    async def by_ids(self, seat_ids: Iterable[SeatId]) -> list[Seat]:
        return [s.to_domain() for s in await self._get_entities(list(seat_ids))]

    async def driver_seat(self, channel_id: ChannelId) -> Seat:
        rows = await self._seats(
            select(SeatEntity).where(SeatEntity.channel_id == channel_id, SeatEntity.role == "driver")
        )
        if not rows:
            raise NotFound("seat", f"driver of {channel_id}")
        return rows[0]

    async def by_entity(self, channel_id: ChannelId, entity_id: EntityId) -> Seat | None:
        rows = await self._seats(
            select(SeatEntity).where(SeatEntity.channel_id == channel_id, SeatEntity.entity_id == entity_id)
        )
        return rows[0] if rows else None

    async def usage_count(self, seat_id: SeatId) -> int:
        authored = select(func.count()).where(EventEntity.author_seat_id == seat_id).scalar_subquery()
        heard = select(func.count()).where(EventAudienceEntity.seat_id == seat_id).scalar_subquery()
        return (await self._execute(select(authored + heard))).scalar_one()


# ---------------------------------------------------------------- sub_channels
class SqlSubChannelRepository(BaseEntityRepository[SubChannelEntity]):
    async def _hydrate(self, entities: Sequence[SubChannelEntity]) -> list[SubChannel]:
        if not entities:
            return []
        members: dict[SubChannelId, list[SeatId]] = {e.id: [] for e in entities}
        rows = await self._execute(
            select(SubChannelMemberEntity.sub_channel_id, SubChannelMemberEntity.seat_id)
            .where(SubChannelMemberEntity.sub_channel_id.in_(list(members)))
            .order_by(SubChannelMemberEntity.seat_id)
        )
        for sub_id, seat_id in rows:
            members[sub_id].append(seat_id)
        return [e.to_domain(tuple(members[e.id])) for e in entities]

    async def _many(self, stmt: Select[SubChannelEntity]) -> list[SubChannel]:
        return await self._hydrate(list((await self._execute(stmt)).scalars()))

    async def get(self, sub_id: SubChannelId) -> SubChannel | None:
        out = await self._many(select(SubChannelEntity).where(SubChannelEntity.id == sub_id))
        return out[0] if out else None

    async def add(self, s: SubChannel) -> None:
        await self._add_entity(SubChannelEntity.from_domain(s))
        if s.member_seat_ids:
            await self._execute(
                insert(SubChannelMemberEntity),
                [{"sub_channel_id": s.id, "seat_id": m} for m in s.member_seat_ids],
            )

    async def save(self, s: SubChannel) -> None:
        await self._execute(
            update(SubChannelEntity)
            .where(SubChannelEntity.id == s.id)
            .values(status=s.status, summary_event_id=s.summary_event_id, closed_at=s.closed_at)
        )

    async def by_act(self, act_id: ActId, *, status: str | None = None) -> list[SubChannel]:
        stmt = select(SubChannelEntity).where(SubChannelEntity.act_id == act_id)
        if status:
            stmt = stmt.where(SubChannelEntity.status == status)
        return await self._many(stmt.order_by(SubChannelEntity.created_at, SubChannelEntity.id))

    async def by_acts(self, act_ids: Sequence[ActId]) -> list[SubChannel]:
        if not act_ids:
            return []
        return await self._many(select(SubChannelEntity).where(SubChannelEntity.act_id.in_(list(act_ids))))

    async def delete_by_act(self, act_id: ActId) -> None:
        await self._execute(delete(SubChannelEntity).where(SubChannelEntity.act_id == act_id))

    async def delete_empty_for_run(self, act_id: ActId, run_id: RunId) -> int:
        has_events = exists().where(EventEntity.sub_channel_id == SubChannelEntity.id)
        res = await self._execute(
            delete(SubChannelEntity).where(
                SubChannelEntity.act_id == act_id, SubChannelEntity.run_id == run_id, ~has_events
            )
        )
        return int(getattr(res, "rowcount", 0) or 0)


# ---------------------------------------------------------------- events
def _lineage_order(act_ids: Sequence[ActId]) -> ColumnElement[int]:
    """事件按血统位置排序（根在前），再按幕内 seq。"""
    return case({a: i for i, a in enumerate(act_ids)}, value=EventEntity.act_id, else_=len(act_ids))


# 外连接：SQLAlchemy 的类型不表达 NULL，右侧列在行里实际可能是 None（to_domain 接受 None）。
def _with_sub_kind() -> Select[EventEntity, SubChannelKind]:
    return select(EventEntity, SubChannelEntity.kind).outerjoin(
        SubChannelEntity, SubChannelEntity.id == EventEntity.sub_channel_id
    )


class SqlEventRepository(BaseEntityRepository[EventEntity]):
    async def _events(self, stmt: Select[EventEntity, SubChannelKind]) -> list[Event]:
        return [e.to_domain(kind) for e, kind in (await self._execute(stmt))]

    async def next_seq(self, act_id: ActId) -> int:
        stmt = select(func.coalesce(func.max(EventEntity.seq), 0) + 1).where(EventEntity.act_id == act_id)
        return (await self._execute(stmt)).scalar_one()

    async def max_seq(self, act_id: ActId) -> int:
        stmt = select(func.coalesce(func.max(EventEntity.seq), 0)).where(EventEntity.act_id == act_id)
        return (await self._execute(stmt)).scalar_one()

    async def add(self, e: Event) -> None:
        # 受众表由触发器 trg_events_ai_audience 从 audience_json 派生（INV-1，写入时快照）
        await self._add_entity(EventEntity.from_domain(e))

    async def get(self, event_id: EventId) -> Event | None:
        out = await self._events(_with_sub_kind().where(EventEntity.id == event_id))
        return out[0] if out else None

    async def get_many(self, event_ids: Iterable[EventId]) -> list[Event]:
        ids = list(dict.fromkeys(event_ids))
        if not ids:
            return []
        return await self._events(_with_sub_kind().where(EventEntity.id.in_(ids)).order_by(EventEntity.seq))

    async def by_acts(self, act_ids: Sequence[ActId]) -> list[Event]:
        if not act_ids:
            return []
        return await self._events(
            _with_sub_kind()
            .where(EventEntity.act_id.in_(list(act_ids)))
            .order_by(_lineage_order(act_ids), EventEntity.seq)
        )

    async def visible(self, seat_id: SeatId, act_ids: Sequence[ActId], upto: tuple[ActId, int] | None) -> list[Event]:
        if not act_ids:
            return []
        stmt = (
            _with_sub_kind()
            .join(
                EventAudienceEntity,
                and_(EventAudienceEntity.event_id == EventEntity.id, EventAudienceEntity.seat_id == seat_id),
            )
            .where(EventEntity.act_id.in_(list(act_ids)))
        )
        if upto is not None:
            stmt = stmt.where(or_(EventEntity.act_id != upto[0], EventEntity.seq <= upto[1]))
        return await self._events(stmt.order_by(_lineage_order(act_ids), EventEntity.seq))

    async def by_sub_channel(self, sub_id: SubChannelId) -> list[Event]:
        return await self._events(
            _with_sub_kind().where(EventEntity.sub_channel_id == sub_id).order_by(EventEntity.seq)
        )

    async def by_run(self, run_id: RunId) -> list[Event]:
        return await self._events(_with_sub_kind().where(EventEntity.run_id == run_id).order_by(EventEntity.seq))

    async def delete_from_seq(self, act_id: ActId, from_seq: int) -> list[EventId]:
        cond = and_(EventEntity.act_id == act_id, EventEntity.seq >= from_seq)
        ids = list((await self._execute(select(EventEntity.id).where(cond))).scalars())
        await self._execute(delete(EventEntity).where(cond))
        return ids

    async def delete_seq_range(self, act_id: ActId, first_seq: int, last_seq: int) -> int:
        res = await self._execute(
            delete(EventEntity).where(EventEntity.act_id == act_id, EventEntity.seq.between(first_seq, last_seq))
        )
        return int(getattr(res, "rowcount", 0) or 0)

    async def delete_by_run(self, act_id: ActId, run_id: RunId) -> list[EventId]:
        cond = and_(EventEntity.act_id == act_id, EventEntity.run_id == run_id)
        ids = list((await self._execute(select(EventEntity.id).where(cond))).scalars())
        await self._execute(delete(EventEntity).where(cond))
        return ids

    async def delete_by_act(self, act_id: ActId) -> None:
        await self._execute(delete(EventEntity).where(EventEntity.act_id == act_id))

    async def requests(self, act_id: ActId) -> list[Event]:
        return await self._events(
            _with_sub_kind()
            .where(EventEntity.act_id == act_id, EventEntity.kind == "request")
            .order_by(EventEntity.seq)
        )

    async def count_for_act(self, act_id: ActId) -> int:
        return (await self._execute(select(func.count()).where(EventEntity.act_id == act_id))).scalar_one()

    async def structured_events(
        self, act_ids: Sequence[ActId], as_seat: SeatId | None = None
    ) -> list[StructuredEventRef]:
        events = await self.visible(as_seat, act_ids, None) if as_seat else await self.by_acts(act_ids)
        return [
            StructuredEventRef(event_id=e.id, act_id=e.act_id, seq=e.seq, triple=e.content.structured)
            for e in events
            if e.content.structured is not None
        ]

    async def search(self, act_ids: Sequence[ActId], q: str, limit: int = 50) -> list[Event]:
        if not act_ids or not q.strip():
            return []
        return await self._events(
            _with_sub_kind()
            .where(EventEntity.act_id.in_(list(act_ids)), EventEntity.text.contains(q.strip(), autoescape=True))
            .limit(limit)
        )


__all__ = [
    "SqlChannelRepository",
    "SqlEventRepository",
    "SqlSeatRepository",
    "SqlSubChannelRepository",
]
