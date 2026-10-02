"""档案与调用记录的用例（20-agents.md §6）。用例拿 ``uow`` 作第一个参数、不提交（CONVENTIONS §3）。"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from typing import Any

from fireside_kernel.clock import iso
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.ids import new_agent_profile_id

from fireside_agents.model import (
    ROLES,
    AgentProfile,
    AgentTrace,
    MonologuePolicy,
    default_profile,
    validate_profile,
)

logger = logging.getLogger(__name__)

_EDITABLE = ("worldview", "style", "instructions", "tools", "monologue", "max_tool_calls")


def effective_profiles(uow: Any, channel_id: str) -> list[AgentProfile]:
    """每个非 actor 角色一份 + 每个角色席位一份；没持久化的用缺省档案（``persisted=False``）。"""
    if uow.channels.get(channel_id) is None:
        raise NotFound("channel", channel_id)
    stored = {p.key: p for p in uow.agent_profiles.by_channel(channel_id)}
    out: list[AgentProfile] = []
    for role in ROLES:
        if role == "actor":
            continue
        out.append(stored.get((channel_id, role, None)) or default_profile(channel_id, role))  # type: ignore[arg-type]
    for seat in uow.seats.by_channel(channel_id):
        if seat.role != "character":
            continue
        out.append(stored.get((channel_id, "actor", seat.id)) or default_profile(channel_id, "actor", seat.id))
    return out


def upsert_profile(uow: Any, channel_id: str, *, role: str, seat_id: str | None = None, **fields: Any) -> AgentProfile:
    """写一份档案（不存在则建，存在则 version+1）。只接受 ``_EDITABLE`` 中的字段。"""
    if uow.channels.get(channel_id) is None:
        raise NotFound("channel", channel_id)
    unknown = sorted(set(fields) - set(_EDITABLE))
    if unknown:
        raise ValidationError("这些字段不能在档案里设置", {"fields": unknown, "allowed": list(_EDITABLE)})
    if role == "actor":
        seat = uow.seats.get(seat_id) if seat_id else None
        if seat is None or seat.channel_id != channel_id:
            raise NotFound("seat", seat_id or "")
        if seat.role != "character":
            raise ValidationError("驱动席不是角色，没有 actor 档案", {"seat_id": seat_id})
    now = uow.clock.now()
    current = uow.agent_profiles.find(channel_id, role, seat_id)
    base = current or AgentProfile(
        id=new_agent_profile_id(),
        channel_id=channel_id,
        role=role,  # type: ignore[arg-type]
        seat_id=seat_id,
        version=0,
        created_at=now,
    )
    changes: dict[str, Any] = {}
    for k, v in fields.items():
        if k == "tools":
            changes[k] = tuple(v or ())
        elif k == "monologue":
            changes[k] = v if isinstance(v, MonologuePolicy) else MonologuePolicy.from_dict(v)
        elif k == "max_tool_calls":
            changes[k] = int(v)
        else:
            changes[k] = str(v or "")
    profile = validate_profile(
        replace(
            base, **changes, version=base.version + 1, updated_at=now, created_at=base.created_at or now, persisted=True
        )
    )
    saved = uow.agent_profiles.upsert(profile)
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


def reset_profile(uow: Any, channel_id: str, profile_id: str) -> AgentProfile:
    """删掉持久化档案，回到缺省。返回此后的有效档案。"""
    p = uow.agent_profiles.get(profile_id)
    if p is None or p.channel_id != channel_id:
        raise NotFound("agent_profile", profile_id)
    uow.agent_profiles.delete(profile_id)
    logger.info("agent profile reset id=%s channel=%s role=%s seat=%s", profile_id, channel_id, p.role, p.seat_id)
    return default_profile(channel_id, p.role, p.seat_id)


def list_traces(uow: Any, channel_id: str, **filters: Any) -> list[AgentTrace]:
    return uow.agent_traces.list(channel_id=channel_id, **filters)


def get_trace(uow: Any, trace_id: str) -> AgentTrace:
    t = uow.agent_traces.get(trace_id)
    if t is None:
        raise NotFound("agent_trace", trace_id)
    return t


def prune_traces(uow: Any, days: int) -> int:
    cutoff = uow.clock.now() - timedelta(days=days)
    n = uow.agent_traces.prune(iso(cutoff))
    logger.info("pruned %d agent trace(s) older than %d day(s)", n, days)
    return n


# ---------------------------------------------------------------- 端口实现（经 UoW）
class UowProfileSource:
    """``ProfileSource``：只读 UoW 取档案（宿主每次构造实例都读一次，改了立刻生效）。"""

    def __init__(self, uow_factory: Callable[..., Any]) -> None:
        self.uow_factory = uow_factory

    def get(self, channel_id: str, role: str, seat_id: str | None = None) -> AgentProfile | None:
        with self.uow_factory(readonly=True) as u:
            return u.agent_profiles.find(channel_id, role, seat_id)


class UowTraceSink:
    """``TraceSink``：独立短写事务（模型调用已经结束，不会把调用包进写事务）。"""

    def __init__(self, uow_factory: Callable[..., Any]) -> None:
        self.uow_factory = uow_factory

    def record(self, trace: AgentTrace) -> None:
        with self.uow_factory() as u:
            u.agent_traces.add(trace)
            u.commit()


__all__ = [
    "UowProfileSource",
    "UowTraceSink",
    "effective_profiles",
    "get_trace",
    "list_traces",
    "prune_traces",
    "reset_profile",
    "upsert_profile",
]
