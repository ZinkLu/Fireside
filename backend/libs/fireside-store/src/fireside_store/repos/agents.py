"""agents 仓储（20-agents.md §6）：agent_profiles（结构与元数据）/ agent_traces（缓存与支撑，可清空）。"""

from __future__ import annotations

import logging
from datetime import datetime

from fireside_agents.model import AgentProfile, AgentTrace
from fireside_kernel.ids import ActId, AgentProfileId, AgentTraceId, ChannelId, RunId, SeatId
from sqlalchemy import ColumnElement, and_, delete, select, true
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from fireside_store.entities.agents import AgentProfileEntity, AgentTraceEntity
from fireside_store.orm.repository import BaseEntityRepository

logger = logging.getLogger(__name__)

TRACE_LIST_MAX = 500


class SqlAgentProfileRepository(BaseEntityRepository[AgentProfileEntity]):
    async def get(self, profile_id: AgentProfileId) -> AgentProfile | None:
        e = await self._get_entity(profile_id)
        return e.to_domain() if e else None

    async def find(self, channel_id: ChannelId, role: str, seat_id: SeatId | None = None) -> AgentProfile | None:
        p = AgentProfileEntity
        seat_cond = p.seat_id.is_(None) if seat_id is None else p.seat_id == seat_id
        row = (
            await self._execute(select(p).where(p.channel_id == channel_id, p.role == role, seat_cond))
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def by_channel(self, channel_id: ChannelId) -> list[AgentProfile]:
        p = AgentProfileEntity
        rows = await self._execute(select(p).where(p.channel_id == channel_id).order_by(p.role, p.seat_id))
        return [r.to_domain() for r in rows.scalars()]

    async def upsert(self, profile: AgentProfile) -> AgentProfile:
        e = AgentProfileEntity.from_domain(profile)
        values = self._columns(
            AgentProfileEntity,
            id=e.id,
            channel_id=e.channel_id,
            role=e.role,
            seat_id=e.seat_id,
            worldview=e.worldview,
            style=e.style,
            instructions=e.instructions,
            tools=e.tools,
            monologue=e.monologue,
            max_tool_calls=e.max_tool_calls,
            model=e.model,
            key_act_model=e.key_act_model,
            version=e.version,
            created_at=e.created_at,
            updated_at=e.updated_at,
        )
        stmt = sqlite_insert(AgentProfileEntity).values(values)
        updated = (
            "worldview",
            "style",
            "instructions",
            "tools_json",
            "monologue_json",
            "max_tool_calls",
            "model",
            "key_act_model",
            "version",
            "updated_at",
        )
        await self._execute(
            stmt.on_conflict_do_update(index_elements=["id"], set_={c: stmt.excluded[c] for c in updated})
        )
        # populate_existing：同一会话里先前读过这一行时，身份映射里是旧值
        p = AgentProfileEntity
        row = (
            await self._execute(select(p).where(p.id == profile.id).execution_options(populate_existing=True))
        ).scalar_one_or_none()
        if row is None:  # pragma: no cover - 刚写入的行必然存在
            raise RuntimeError(f"agent profile {profile.id} vanished after upsert")
        saved = row.to_domain()
        logger.debug("agent profile %s upserted (version=%d)", saved.id, saved.version)
        return saved

    async def delete(self, profile_id: AgentProfileId) -> bool:
        return await self._delete_by_id(profile_id) == 1


class SqlAgentTraceRepository(BaseEntityRepository[AgentTraceEntity]):
    async def add(self, trace: AgentTrace) -> None:
        await self._add_entity(AgentTraceEntity.from_domain(trace))
        logger.debug("agent trace %s inserted (role=%s outcome=%s)", trace.id, trace.role, trace.outcome)

    async def get(self, trace_id: AgentTraceId) -> AgentTrace | None:
        e = await self._get_entity(trace_id)
        return e.to_domain() if e else None

    async def list(
        self,
        *,
        channel_id: ChannelId | None = None,
        run_id: RunId | None = None,
        act_id: ActId | None = None,
        seat_id: SeatId | None = None,
        limit: int = 50,
    ) -> list[AgentTrace]:
        t = AgentTraceEntity
        conds: list[ColumnElement[bool]] = [
            col == value
            for col, value in ((t.channel_id, channel_id), (t.run_id, run_id), (t.act_id, act_id), (t.seat_id, seat_id))
            if value
        ]
        stmt = (
            select(t)
            .where(and_(true(), *conds))
            .order_by(t.started_at.desc(), t.id.desc())
            .limit(max(1, min(limit, TRACE_LIST_MAX)))
        )
        return [r.to_domain() for r in (await self._execute(stmt)).scalars()]

    async def prune(self, before: datetime) -> int:
        result = await self._execute(delete(AgentTraceEntity).where(AgentTraceEntity.started_at < before))
        n = int(getattr(result, "rowcount", 0) or 0)
        logger.debug("agent traces pruned before=%s count=%d", before.isoformat(), n)
        return n


__all__ = ["SqlAgentProfileRepository", "SqlAgentTraceRepository"]
