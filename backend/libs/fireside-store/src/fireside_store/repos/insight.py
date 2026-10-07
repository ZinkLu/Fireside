"""insight 仓储（ORM）：reminders（09-insight.md §3.1 ReminderRepository）。

``upsert_by_key``：同幕同 ``dedup_key`` 只保留一条；已存在者**保留原状态与 id**（dismissed / used 不被重算覆盖），
只刷新文本与引用。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace

from fireside_insight.domain.reminder import Reminder, ReminderTiming
from fireside_kernel.ids import ActId, ReminderId
from sqlalchemy import delete, select, update

from fireside_store.entities.insight import ReminderData, ReminderEntity
from fireside_store.orm.repository import BaseEntityRepository

logger = logging.getLogger(__name__)


class SqlReminderRepository(BaseEntityRepository[ReminderEntity]):
    async def get(self, reminder_id: ReminderId) -> Reminder | None:
        e = await self._get_entity(reminder_id)
        return e.to_domain() if e else None

    async def list_for_act(self, act_id: ActId, timing: ReminderTiming | None = None) -> list[Reminder]:
        r = ReminderEntity
        stmt = select(r).where(r.act_id == act_id)
        if timing:
            stmt = stmt.where(r.timing == timing).order_by(r.created_at, r.id)
        else:
            stmt = stmt.order_by(r.timing.desc(), r.created_at, r.id)  # pre 在 post 之前（文本降序）
        rows = await self._execute(stmt)
        return [e.to_domain() for e in rows.scalars()]

    async def _existing(self, act_id: ActId, keys: Sequence[str]) -> dict[str, Reminder]:
        r = ReminderEntity
        rows = await self._execute(select(r).where(r.act_id == act_id, r.dedup_key.in_(list(keys))))
        return {e.dedup_key: e.to_domain() for e in rows.scalars()}

    async def upsert_by_key(self, items: Sequence[Reminder]) -> list[Reminder]:
        if not items:
            return []
        by_act: dict[ActId, list[Reminder]] = {}
        for it in items:
            by_act.setdefault(it.act_id, []).append(it)
        existing: dict[tuple[ActId, str], Reminder] = {}
        for act_id, group in by_act.items():
            found = await self._existing(act_id, [it.dedup_key for it in group])
            existing.update({(act_id, k): v for k, v in found.items()})
        out: list[Reminder] = []
        inserted = 0
        for it in items:
            old = existing.get((it.act_id, it.dedup_key))
            if old is None:
                await self._add_entity(ReminderEntity.from_domain(it))
                existing[(it.act_id, it.dedup_key)] = it
                inserted += 1
                out.append(it)
                continue
            await self._execute(
                update(ReminderEntity).where(ReminderEntity.id == old.id).values(data=ReminderData.of(it))
            )
            out.append(
                replace(
                    old,
                    text=it.text,
                    fact_ids=it.fact_ids,
                    entity_ids=it.entity_ids,
                    annotation_id=it.annotation_id,
                )
            )
        logger.debug("reminders upserted: %d (inserted=%d refreshed=%d)", len(out), inserted, len(out) - inserted)
        return out

    async def save(self, item: Reminder) -> None:
        await self._execute(
            update(ReminderEntity)
            .where(ReminderEntity.id == item.id)
            .values(status=item.status, data=ReminderData.of(item))
        )

    async def delete_unshown_not_in(self, act_id: ActId, timing: ReminderTiming, keys: Sequence[str]) -> None:
        r = ReminderEntity
        stmt = delete(r).where(r.act_id == act_id, r.timing == timing, r.status == "shown")
        if keys:
            stmt = stmt.where(r.dedup_key.not_in(list(keys)))
        result = await self._execute(stmt)
        n = int(getattr(result, "rowcount", 0) or 0)
        if n:
            logger.debug("reminders pruned act=%s timing=%s removed=%d", act_id, timing, n)

    async def delete_for_act(self, act_id: ActId, timing: ReminderTiming | None = None) -> None:
        """删本幕的提醒；给了 ``timing`` 只删这一类（redo 只删事后提醒）。"""
        stmt = delete(ReminderEntity).where(ReminderEntity.act_id == act_id)
        if timing is not None:
            stmt = stmt.where(ReminderEntity.timing == timing)
        result = await self._execute(stmt)
        logger.debug("reminders deleted act=%s removed=%s", act_id, getattr(result, "rowcount", None))


__all__ = ["SqlReminderRepository"]
