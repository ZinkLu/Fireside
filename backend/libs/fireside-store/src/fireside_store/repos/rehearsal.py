"""rehearsal 仓储（ORM）：act_records / runs / advance_tasks。"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from fireside_kernel.ids import ActId, BranchId, ChannelId, RunId, SeatId, TaskId
from fireside_rehearsal.domain.model import ActRecord, AdvanceTask, Run
from sqlalchemy import Select, delete, func, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from fireside_store.entities.rehearsal import ActRecordEntity, AdvanceTaskEntity, RunEntity
from fireside_store.entities.timeline import ActEntity
from fireside_store.orm.repository import BaseEntityRepository
from fireside_store.orm.session import get_clock

logger = logging.getLogger(__name__)

ACTIVE_RUN_STATUSES = ("queued", "running", "awaiting_human")


class SqlActRecordRepository(BaseEntityRepository[ActRecordEntity]):
    async def get(self, act_id: ActId) -> ActRecord | None:
        e = await self._get_entity(act_id)
        return e.to_domain() if e else None

    async def by_ids(self, act_ids: Sequence[ActId]) -> dict[ActId, ActRecord]:
        return {e.act_id: e.to_domain() for e in await self._get_entities(list(act_ids))}

    async def save(self, rec: ActRecord) -> None:
        """插入或更新（定稿后只有 is_key_act 可改；触发器兜底）。"""
        now = get_clock().now()
        values = {
            "kind": rec.kind,
            "direction": rec.direction,
            "present_seat_ids": tuple(rec.present_seat_ids),
            "plan": rec.plan,
            "summary": rec.summary,
            "usage": rec.usage,
            "is_key_act": rec.is_key_act,
            "updated_at": now,
        }
        if await self._get_entity(rec.act_id) is None:
            await self._add_entity(ActRecordEntity.from_domain(rec, updated_at=now))
        else:
            await self._execute(update(ActRecordEntity).where(ActRecordEntity.act_id == rec.act_id).values(**values))

    async def set_key_act(self, act_id: ActId, value: bool) -> None:
        await self._execute(
            update(ActRecordEntity)
            .where(ActRecordEntity.act_id == act_id)
            .values(is_key_act=value, updated_at=get_clock().now())
        )

    async def count_key_acts(self, channel_id: ChannelId) -> int:
        """剧本里被标成关键幕的幕数（剧本列表的摘要）。"""
        rows = await self._execute(
            select(func.count())
            .select_from(ActRecordEntity)
            .join(ActEntity, ActEntity.id == ActRecordEntity.act_id)
            .where(ActEntity.channel_id == channel_id, ActRecordEntity.is_key_act.is_(True))
        )
        return rows.scalar_one()

    async def present_seat_ids(self, act_id: ActId) -> list[SeatId] | None:
        rows = await self._execute(select(ActRecordEntity.present_seat_ids).where(ActRecordEntity.act_id == act_id))
        found = rows.scalar_one_or_none()
        return list(found) if found is not None else None

    async def direction_text(self, act_id: ActId) -> str | None:
        rows = await self._execute(select(ActRecordEntity.direction).where(ActRecordEntity.act_id == act_id))
        d = rows.scalar_one_or_none()
        return d.text if d is not None else None

    async def delete(self, act_id: ActId) -> None:
        await self._execute(delete(ActRecordEntity).where(ActRecordEntity.act_id == act_id))


class SqlRunRepository(BaseEntityRepository[RunEntity]):
    async def _runs(self, stmt: Select[RunEntity]) -> list[Run]:
        return [r.to_domain() for r in (await self._execute(stmt)).scalars()]

    async def get(self, run_id: RunId) -> Run | None:
        e = await self._get_entity(run_id)
        return e.to_domain() if e else None

    async def add(self, run: Run) -> None:
        await self._add_entity(RunEntity.from_domain(run))

    async def save(self, run: Run) -> None:
        await self._execute(
            update(RunEntity)
            .where(RunEntity.id == run.id)
            .values(
                status=run.status,
                plan=run.plan,
                cursor=run.cursor,
                awaiting=run.awaiting,
                first_seq=run.first_seq,
                last_seq=run.last_seq,
                usage=run.usage,
                error=run.error,
                started_at=run.started_at,
                ended_at=run.ended_at,
            )
        )

    async def for_act(self, act_id: ActId) -> list[Run]:
        return await self._runs(
            select(RunEntity).where(RunEntity.act_id == act_id).order_by(RunEntity.created_at, RunEntity.id)
        )

    async def active_for_branch(self, branch_id: BranchId) -> Run | None:
        runs = await self._runs(
            select(RunEntity)
            .where(RunEntity.branch_id == branch_id, RunEntity.status.in_(ACTIVE_RUN_STATUSES))
            .limit(1)
        )
        return runs[0] if runs else None

    async def active_for_act(self, act_id: ActId) -> Run | None:
        runs = await self._runs(
            select(RunEntity).where(RunEntity.act_id == act_id, RunEntity.status.in_(ACTIVE_RUN_STATUSES)).limit(1)
        )
        return runs[0] if runs else None

    async def all_active(self) -> list[Run]:
        return await self._runs(select(RunEntity).where(RunEntity.status.in_(ACTIVE_RUN_STATUSES)))


class SqlAdvanceTaskRepository(BaseEntityRepository[AdvanceTaskEntity]):
    async def get(self, task_id: TaskId) -> AdvanceTask | None:
        e = await self._get_entity(task_id)
        return e.data if e else None

    async def add(self, t: AdvanceTask) -> None:
        await self._execute(
            sqlite_insert(AdvanceTaskEntity).values(
                self._columns(
                    AdvanceTaskEntity,
                    id=t.id,
                    branch_id=t.branch_id,
                    channel_id=t.channel_id,
                    status=t.status,
                    data=t,
                    created_at=t.created_at,
                    updated_at=t.updated_at,
                )
            )
        )

    async def save(self, t: AdvanceTask) -> None:
        await self._execute(
            update(AdvanceTaskEntity)
            .where(AdvanceTaskEntity.id == t.id)
            .values(status=t.status, data=t, updated_at=t.updated_at)
        )

    async def active(self) -> list[AdvanceTask]:
        rows = await self._execute(select(AdvanceTaskEntity).where(AdvanceTaskEntity.status.in_(("queued", "running"))))
        return [e.data for e in rows.scalars()]


__all__ = ["SqlActRecordRepository", "SqlAdvanceTaskRepository", "SqlRunRepository"]
