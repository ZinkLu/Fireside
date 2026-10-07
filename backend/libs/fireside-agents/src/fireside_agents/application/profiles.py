"""档案与调用记录的用例（20-agents.md §6）：``AgentProfileService``，不开 / 不提交事务（CONVENTIONS §3）。

另有两个端口实现（IoC Service）：``RepoProfileSource``（只读，不开事务）与 ``RepoTraceSink``（自己开短写事务）。
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import timedelta

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.ids import ActId, AgentProfileId, AgentTraceId, ChannelId, RunId, SeatId, new_agent_profile_id
from fireside_kernel.repositories import TransactionScope

from fireside_agents.model import (
    STORY_ROLES,
    AgentProfile,
    AgentRole,
    AgentTrace,
    MonologuePolicy,
    check_story_role,
    default_profile,
    validate_profile,
)
from fireside_agents.ports import AgentProfileRepository, AgentTraceRepository, ChannelLookup, SeatLookup

logger = logging.getLogger(__name__)

_EDITABLE = ("worldview", "style", "instructions", "tools", "monologue", "max_tool_calls", "model", "key_act_model")


def _role(role: str) -> AgentRole:
    check_story_role(role)
    return role  # pyrefly: ignore[bad-return] - 上一行已校验是剧本角色（AgentRole 的成员）


def _text(v: object) -> str:
    return str(v or "")


def _optional_model(v: object) -> str | None:
    return (str(v).strip() or None) if v is not None else None  # 空 = 跟角色模板


def _tools(v: object) -> tuple[str, ...]:
    if not v:
        return ()
    if isinstance(v, str) or not isinstance(v, Iterable):
        raise ValidationError("工具列表格式不对", {"tools": repr(v)})
    return tuple(str(x) for x in v)


def _max_tool_calls(v: object) -> int:
    if isinstance(v, bool) or not isinstance(v, int | float | str):
        raise ValidationError("工具调用上限必须是整数", {"max_tool_calls": repr(v)})
    return int(v)


def _apply(base: AgentProfile, fields: Mapping[str, object]) -> AgentProfile:
    """把 API 部分更新体规整成档案字段的类型并写到 ``base`` 上（调用方已校验键 ⊆ ``_EDITABLE``）。"""
    p = base
    for k, v in fields.items():
        if k == "tools":
            p = replace(p, tools=_tools(v))
        elif k == "monologue":
            p = replace(p, monologue=v if isinstance(v, MonologuePolicy) else _monologue(v))
        elif k == "max_tool_calls":
            p = replace(p, max_tool_calls=_max_tool_calls(v))
        elif k == "model":
            p = replace(p, model=_optional_model(v))
        elif k == "key_act_model":
            p = replace(p, key_act_model=_optional_model(v))
        elif k == "worldview":
            p = replace(p, worldview=_text(v))
        elif k == "style":
            p = replace(p, style=_text(v))
        elif k == "instructions":
            p = replace(p, instructions=_text(v))
    return p


def _monologue(v: object) -> MonologuePolicy:
    if v is None:
        return MonologuePolicy()
    if isinstance(v, Mapping):
        return MonologuePolicy.from_dict({str(k): val for k, val in v.items()})
    raise ValidationError("独白策略格式不对", {"monologue": repr(v)})


class AgentProfileService(BaseService):
    """档案与调用记录的用例。"""

    agent_profiles: AgentProfileRepository
    agent_traces: AgentTraceRepository
    channels: ChannelLookup
    seats: SeatLookup
    clock: Clock

    async def effective_profiles(self, channel_id: ChannelId) -> list[AgentProfile]:
        """每个非 actor 角色一份 + 每个角色席位一份；没持久化的用缺省档案（``persisted=False``）。"""
        if await self.channels.get(channel_id) is None:
            raise NotFound("channel", channel_id)
        stored = {p.key: p for p in await self.agent_profiles.by_channel(channel_id)}
        out: list[AgentProfile] = []
        for role in STORY_ROLES:
            if role == "actor":
                continue
            out.append(stored.get((channel_id, role, None)) or default_profile(channel_id, _role(role)))
        for seat in await self.seats.by_channel(channel_id):
            if seat.role != "character":
                continue
            out.append(stored.get((channel_id, "actor", seat.id)) or default_profile(channel_id, "actor", seat.id))
        return out

    async def upsert_profile(
        self, channel_id: ChannelId, *, role: str, seat_id: SeatId | None = None, **fields: object
    ) -> AgentProfile:
        """写一份档案（不存在则建，存在则 version+1）。只接受 ``_EDITABLE`` 中的字段。

        ``fields`` 来自 API 的部分更新体（键不定，值由 ``_apply`` 按字段名各自规整）。
        """
        logger.info(
            "upsert agent profile channel=%s role=%s seat=%s fields=%s", channel_id, role, seat_id, sorted(fields)
        )
        if await self.channels.get(channel_id) is None:
            raise NotFound("channel", channel_id)
        unknown = sorted(set(fields) - set(_EDITABLE))
        if unknown:
            raise ValidationError("这些字段不能在档案里设置", {"fields": unknown, "allowed": list(_EDITABLE)})
        if role == "actor":
            seat = await self.seats.get(seat_id) if seat_id else None
            if seat is None or seat.channel_id != channel_id:
                raise NotFound("seat", seat_id or "")
            if seat.role != "character":
                raise ValidationError("驱动席不是角色，没有 actor 档案", {"seat_id": seat_id})
        now = self.clock.now()
        current = await self.agent_profiles.find(channel_id, role, seat_id)
        base = current or AgentProfile(
            id=new_agent_profile_id(),
            channel_id=channel_id,
            role=_role(role),
            seat_id=seat_id,
            version=0,
            created_at=now,
        )
        profile = validate_profile(
            replace(
                _apply(base, fields),
                version=base.version + 1,
                updated_at=now,
                created_at=base.created_at or now,
                persisted=True,
            )
        )
        saved = await self.agent_profiles.upsert(profile)
        logger.info(
            "agent profile saved id=%s channel=%s role=%s seat=%s version=%d tools=%s monologue=%s",
            saved.id,
            channel_id,
            role,
            seat_id,
            saved.version,
            list(saved.tools),
            saved.monologue.mode,
        )
        return saved

    async def reset_profile(self, channel_id: ChannelId, profile_id: AgentProfileId) -> AgentProfile:
        """删掉持久化档案，回到缺省。返回此后的有效档案。"""
        p = await self.agent_profiles.get(profile_id)
        if p is None or p.channel_id != channel_id:
            raise NotFound("agent_profile", profile_id)
        await self.agent_profiles.delete(profile_id)
        logger.info("agent profile reset id=%s channel=%s role=%s seat=%s", profile_id, channel_id, p.role, p.seat_id)
        return default_profile(channel_id, p.role, p.seat_id)

    async def list_traces(
        self,
        channel_id: ChannelId,
        *,
        run_id: RunId | None = None,
        act_id: ActId | None = None,
        seat_id: SeatId | None = None,
        limit: int = 50,
    ) -> list[AgentTrace]:
        traces = list(
            await self.agent_traces.list(
                channel_id=channel_id, run_id=run_id, act_id=act_id, seat_id=seat_id, limit=limit
            )
        )
        logger.debug(
            "listed %d agent trace(s) channel=%s run=%s act=%s seat=%s",
            len(traces),
            channel_id,
            run_id,
            act_id,
            seat_id,
        )
        return traces

    async def get_trace(self, trace_id: AgentTraceId) -> AgentTrace:
        t = await self.agent_traces.get(trace_id)
        if t is None:
            raise NotFound("agent_trace", trace_id)
        return t

    async def prune_traces(self, days: int) -> int:
        cutoff = self.clock.now() - timedelta(days=days)
        n = await self.agent_traces.prune(cutoff)
        logger.info("pruned %d agent trace(s) older than %d day(s)", n, days)
        return n


# ---------------------------------------------------------------- 端口实现（经仓储）
class RepoProfileSource(BaseService):
    """``ProfileSource``：只读取档案（不开事务；宿主每次构造实例都读一次，改了立刻生效）。"""

    agent_profiles: AgentProfileRepository

    async def get(self, channel_id: ChannelId, role: str, seat_id: SeatId | None = None) -> AgentProfile | None:
        found = await self.agent_profiles.find(channel_id, role, seat_id)
        logger.debug(
            "profile source channel=%s role=%s seat=%s → %s", channel_id, role, seat_id, found.id if found else None
        )
        return found


class RepoTraceSink(BaseService):
    """``TraceSink``：独立短写事务（模型调用已经结束，不会把调用包进写事务）。"""

    agent_traces: AgentTraceRepository
    transaction: TransactionScope

    async def record(self, trace: AgentTrace) -> None:
        async with self.transaction():
            await self.agent_traces.add(trace)
        logger.debug("agent trace %s recorded (role=%s outcome=%s)", trace.id, trace.role, trace.outcome)


__all__ = ["AgentProfileService", "RepoProfileSource", "RepoTraceSink"]
