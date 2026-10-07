"""timeline 仓储（ORM）：timelines / acts / branches；血统与子树用递归 CTE（14-store.md §4.10）。"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import datetime

from fireside_kernel.errors import NotFound
from fireside_kernel.ids import ActId, BranchId, ChannelId
from fireside_timeline.domain.model import Act, Branch, Scene, Timeline
from sqlalchemy import CTE, Select, func, select, update

from fireside_store.entities.timeline import ActEntity, BranchEntity, TimelineEntity
from fireside_store.orm.repository import BaseEntityRepository
from fireside_store.orm.session import get_clock

logger = logging.getLogger(__name__)


class SqlTimelineRepository(BaseEntityRepository[TimelineEntity]):
    async def get(self, channel_id: ChannelId) -> Timeline | None:
        e = await self._get_entity(channel_id)
        return e.to_domain() if e else None

    async def add(self, t: Timeline) -> None:
        await self._add_entity(TimelineEntity.from_domain(t))

    async def save(self, t: Timeline) -> None:
        await self._execute(
            update(TimelineEntity)
            .where(TimelineEntity.channel_id == t.channel_id)
            .values(canon_branch_id=t.canon_branch_id, root_act_id=t.root_act_id)
        )


def _lineage_cte(act_id: ActId) -> CTE:
    """从 ``act_id`` 沿 parent_act_id 向上到根。"""
    base = select(ActEntity.id, ActEntity.parent_act_id, ActEntity.depth).where(ActEntity.id == act_id)
    lineage = base.cte("lineage", recursive=True)
    step = select(ActEntity.id, ActEntity.parent_act_id, ActEntity.depth).join(
        lineage, ActEntity.id == lineage.c.parent_act_id
    )
    return lineage.union_all(step)


def _subtree_cte(act_id: ActId) -> CTE:
    """``act_id`` 之下（不含自身）未丢弃的全部后代。"""
    base = select(ActEntity.id).where(ActEntity.parent_act_id == act_id, ActEntity.status != "discarded")
    sub = base.cte("sub", recursive=True)
    step = select(ActEntity.id).join(sub, ActEntity.parent_act_id == sub.c.id).where(ActEntity.status != "discarded")
    return sub.union_all(step)


class SqlActRepository(BaseEntityRepository[ActEntity]):
    async def _acts(self, stmt: Select[ActEntity]) -> list[Act]:
        return [a.to_domain() for a in (await self._execute(stmt)).scalars()]

    async def get(self, act_id: ActId) -> Act | None:
        e = await self._get_entity(act_id)
        return e.to_domain() if e else None

    async def by_ids(self, act_ids: Iterable[ActId]) -> list[Act]:
        return [e.to_domain() for e in await self._get_entities(list(act_ids))]

    async def add(self, act: Act) -> None:
        await self._add_entity(ActEntity.from_domain(act))

    async def update_draft_meta(self, act_id: ActId, *, title: str | None, scene: Scene | None) -> Act:
        await self._execute(
            update(ActEntity)
            .where(ActEntity.id == act_id, ActEntity.status == "draft")
            .values(title=title, scene=scene)
        )
        a = await self.get(act_id)
        if a is None:
            raise NotFound("act", act_id)
        return a

    async def mark_committed(self, act_id: ActId, at: datetime) -> bool:
        res = await self._execute(
            update(ActEntity)
            .where(ActEntity.id == act_id, ActEntity.status == "draft")
            .values(status="committed", committed_at=at)
        )
        return getattr(res, "rowcount", 0) == 1

    async def mark_discarded(self, act_id: ActId) -> bool:
        res = await self._execute(
            update(ActEntity).where(ActEntity.id == act_id, ActEntity.status == "draft").values(status="discarded")
        )
        return getattr(res, "rowcount", 0) == 1

    async def lineage(self, act_id: ActId) -> list[Act]:
        lin = _lineage_cte(act_id)
        return await self._acts(select(ActEntity).join(lin, lin.c.id == ActEntity.id).order_by(ActEntity.depth))

    async def lineage_ids(self, act_id: ActId) -> list[ActId]:
        if not act_id:
            return []
        lin = _lineage_cte(act_id)
        rows = await self._execute(select(lin.c.id).order_by(lin.c.depth))
        return list(rows.scalars())

    async def depth_of(self, act_ids: Iterable[ActId]) -> dict[ActId, int]:
        ids = [a for a in dict.fromkeys(act_ids) if a]
        if not ids:
            return {}
        rows = await self._execute(select(ActEntity.id, ActEntity.depth).where(ActEntity.id.in_(ids)))
        return dict(rows.all())

    async def status_of(self, act_id: ActId) -> str | None:
        return (await self._execute(select(ActEntity.status).where(ActEntity.id == act_id))).scalar_one_or_none()

    async def subtree(self, act_id: ActId) -> list[Act]:
        sub = _subtree_cte(act_id)
        return await self._acts(
            select(ActEntity).join(sub, sub.c.id == ActEntity.id).order_by(ActEntity.depth, ActEntity.id)
        )

    async def children(self, act_id: ActId) -> list[Act]:
        return await self._acts(
            select(ActEntity).where(ActEntity.parent_act_id == act_id, ActEntity.status != "discarded")
        )

    async def by_channel(self, channel_id: ChannelId, *, include_discarded: bool = False) -> list[Act]:
        stmt = select(ActEntity).where(ActEntity.channel_id == channel_id)
        if not include_discarded:
            stmt = stmt.where(ActEntity.status != "discarded")
        return await self._acts(stmt.order_by(ActEntity.depth, ActEntity.id))

    async def roots(self, channel_id: ChannelId) -> list[Act]:
        return await self._acts(
            select(ActEntity)
            .where(
                ActEntity.channel_id == channel_id,
                ActEntity.parent_act_id.is_(None),
                ActEntity.status == "committed",
            )
            .order_by(ActEntity.id)
        )

    async def drafts(self) -> list[Act]:
        return await self._acts(select(ActEntity).where(ActEntity.status == "draft"))


class SqlBranchRepository(BaseEntityRepository[BranchEntity]):
    async def get(self, branch_id: BranchId) -> Branch | None:
        e = await self._get_entity(branch_id)
        return e.to_domain() if e else None

    async def add(self, b: Branch) -> None:
        await self._add_entity(BranchEntity.from_domain(b))

    async def save(self, b: Branch) -> None:
        await self._execute(
            update(BranchEntity)
            .where(BranchEntity.id == b.id)
            .values(name=b.name, status=b.status, updated_at=b.updated_at)
        )

    async def by_channel(self, channel_id: ChannelId) -> list[Branch]:
        rows = await self._execute(
            select(BranchEntity)
            .where(BranchEntity.channel_id == channel_id)
            .order_by(BranchEntity.created_at, BranchEntity.id)
        )
        return [b.to_domain() for b in rows.scalars()]

    async def count_active(self, channel_id: ChannelId) -> int:
        stmt = select(func.count()).where(BranchEntity.channel_id == channel_id, BranchEntity.status == "active")
        return (await self._execute(stmt)).scalar_one()

    async def set_draft(self, branch_id: BranchId, act_id: ActId | None, *, expected: ActId | None) -> bool:
        """乐观并发：只有当前草稿指针等于 ``expected`` 时才改。"""
        res = await self._execute(
            update(BranchEntity)
            .where(BranchEntity.id == branch_id, BranchEntity.draft_act_id.is_(expected))
            .values(draft_act_id=act_id, updated_at=get_clock().now())
        )
        return getattr(res, "rowcount", 0) == 1

    async def advance_tip(
        self, branch_id: BranchId, *, expected_tip: ActId | None, new_tip: ActId, expected_draft: ActId
    ) -> bool:
        res = await self._execute(
            update(BranchEntity)
            .where(
                BranchEntity.id == branch_id,
                BranchEntity.tip_act_id.is_(expected_tip),
                BranchEntity.draft_act_id == expected_draft,
            )
            .values(tip_act_id=new_tip, draft_act_id=None, updated_at=get_clock().now())
        )
        return getattr(res, "rowcount", 0) == 1

    async def by_draft(self, act_id: ActId) -> Branch | None:
        rows = await self._execute(select(BranchEntity).where(BranchEntity.draft_act_id == act_id))
        e = rows.scalars().first()
        return e.to_domain() if e else None


__all__ = ["SqlActRepository", "SqlBranchRepository", "SqlTimelineRepository"]
