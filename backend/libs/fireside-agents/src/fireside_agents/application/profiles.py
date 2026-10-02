"""档案与调用记录的用例（20-agents.md §6）。用例拿 ``repos`` 作第一个参数、不开 / 不提交事务（CONVENTIONS §3）。

另有两个端口实现：``RepoProfileSource``（只读，不开事务）与 ``RepoTraceSink``（自己开短写事务）。
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import replace
from datetime import timedelta
from typing import Any

from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.ids import new_agent_profile_id
from fireside_kernel.repositories import TransactionScope

from fireside_agents.model import (
    ROLES,
    AgentProfile,
    AgentRole,
    AgentTrace,
    MonologuePolicy,
    default_profile,
    validate_profile,
)
from fireside_agents.ports import AgentsRepos

logger = logging.getLogger(__name__)

_EDITABLE = ("worldview", "style", "instructions", "tools", "monologue", "max_tool_calls", "model", "key_act_model")


def _role(role: str) -> AgentRole:
    if role not in ROLES:
        raise ValidationError("未知的 Agent 角色", {"role": role, "allowed": list(ROLES)})
    return role  # pyrefly: ignore[bad-return] - 上一行已校验是 AgentRole 的成员


async def effective_profiles(repos: AgentsRepos, channel_id: str) -> list[AgentProfile]:
    """每个非 actor 角色一份 + 每个角色席位一份；没持久化的用缺省档案（``persisted=False``）。"""
    if await repos.channels.get(channel_id) is None:
        raise NotFound("channel", channel_id)
    stored = {p.key: p for p in await repos.agent_profiles.by_channel(channel_id)}
    out: list[AgentProfile] = []
    for role in ROLES:
        if role == "actor":
            continue
        out.append(stored.get((channel_id, role, None)) or default_profile(channel_id, _role(role)))
    for seat in await repos.seats.by_channel(channel_id):
        if seat.role != "character":
            continue
        out.append(stored.get((channel_id, "actor", seat.id)) or default_profile(channel_id, "actor", seat.id))
    return out


async def upsert_profile(
    repos: AgentsRepos, channel_id: str, *, role: str, seat_id: str | None = None, **fields: Any
) -> AgentProfile:
    """写一份档案（不存在则建，存在则 version+1）。只接受 ``_EDITABLE`` 中的字段。

    ``fields`` 来自 API 的部分更新体（键不定，值按字段名各自规整），因此保留 ``**fields: Any``。
    """
    logger.info("upsert agent profile channel=%s role=%s seat=%s fields=%s", channel_id, role, seat_id, sorted(fields))
    if await repos.channels.get(channel_id) is None:
        raise NotFound("channel", channel_id)
    unknown = sorted(set(fields) - set(_EDITABLE))
    if unknown:
        raise ValidationError("这些字段不能在档案里设置", {"fields": unknown, "allowed": list(_EDITABLE)})
    if role == "actor":
        seat = await repos.seats.get(seat_id) if seat_id else None
        if seat is None or seat.channel_id != channel_id:
            raise NotFound("seat", seat_id or "")
        if seat.role != "character":
            raise ValidationError("驱动席不是角色，没有 actor 档案", {"seat_id": seat_id})
    now = repos.clock.now()
    current = await repos.agent_profiles.find(channel_id, role, seat_id)
    base = current or AgentProfile(
        id=new_agent_profile_id(),
        channel_id=channel_id,
        role=_role(role),
        seat_id=seat_id,
        version=0,
        created_at=now,
    )
    changes = {k: _normalize(k, v) for k, v in fields.items()}
    profile = validate_profile(
        replace(
            base, **changes, version=base.version + 1, updated_at=now, created_at=base.created_at or now, persisted=True
        )
    )
    saved = await repos.agent_profiles.upsert(profile)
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


async def reset_profile(repos: AgentsRepos, channel_id: str, profile_id: str) -> AgentProfile:
    """删掉持久化档案，回到缺省。返回此后的有效档案。"""
    p = await repos.agent_profiles.get(profile_id)
    if p is None or p.channel_id != channel_id:
        raise NotFound("agent_profile", profile_id)
    await repos.agent_profiles.delete(profile_id)
    logger.info("agent profile reset id=%s channel=%s role=%s seat=%s", profile_id, channel_id, p.role, p.seat_id)
    return default_profile(channel_id, p.role, p.seat_id)


async def list_traces(
    repos: AgentsRepos,
    channel_id: str,
    *,
    run_id: str | None = None,
    act_id: str | None = None,
    seat_id: str | None = None,
    limit: int = 50,
) -> list[AgentTrace]:
    traces = list(
        await repos.agent_traces.list(channel_id=channel_id, run_id=run_id, act_id=act_id, seat_id=seat_id, limit=limit)
    )
    logger.debug(
        "listed %d agent trace(s) channel=%s run=%s act=%s seat=%s", len(traces), channel_id, run_id, act_id, seat_id
    )
    return traces


async def get_trace(repos: AgentsRepos, trace_id: str) -> AgentTrace:
    t = await repos.agent_traces.get(trace_id)
    if t is None:
        raise NotFound("agent_trace", trace_id)
    return t


async def prune_traces(repos: AgentsRepos, days: int) -> int:
    cutoff = repos.clock.now() - timedelta(days=days)
    n = await repos.agent_traces.prune(cutoff)
    logger.info("pruned %d agent trace(s) older than %d day(s)", n, days)
    return n


def _normalize(field: str, v: Any) -> Any:
    """API 部分更新体里的一个值 → 档案字段的类型。"""
    if field == "tools":
        return tuple(v or ())
    if field == "monologue":
        return v if isinstance(v, MonologuePolicy) else _monologue(v)
    if field == "max_tool_calls":
        return int(v)
    if field in ("model", "key_act_model"):
        return (str(v).strip() or None) if v is not None else None  # 空 = 跟角色模板
    return str(v or "")


def _monologue(v: object) -> MonologuePolicy:
    if v is None:
        return MonologuePolicy()
    if isinstance(v, Mapping):
        return MonologuePolicy.from_dict({str(k): val for k, val in v.items()})
    raise ValidationError("独白策略格式不对", {"monologue": repr(v)})


# ---------------------------------------------------------------- 端口实现（经仓储）
class RepoProfileSource:
    """``ProfileSource``：只读取档案（不开事务；宿主每次构造实例都读一次，改了立刻生效）。"""

    def __init__(self, repos: AgentsRepos) -> None:
        self._repos = repos

    async def get(self, channel_id: str, role: str, seat_id: str | None = None) -> AgentProfile | None:
        found = await self._repos.agent_profiles.find(channel_id, role, seat_id)
        logger.debug(
            "profile source channel=%s role=%s seat=%s → %s", channel_id, role, seat_id, found.id if found else None
        )
        return found


class RepoTraceSink:
    """``TraceSink``：独立短写事务（模型调用已经结束，不会把调用包进写事务）。"""

    def __init__(self, repos: AgentsRepos, transaction: TransactionScope) -> None:
        self._repos = repos
        self._transaction = transaction

    async def record(self, trace: AgentTrace) -> None:
        async with self._transaction():
            await self._repos.agent_traces.add(trace)
        logger.debug("agent trace %s recorded (role=%s outcome=%s)", trace.id, trace.role, trace.outcome)


__all__ = [
    "RepoProfileSource",
    "RepoTraceSink",
    "effective_profiles",
    "get_trace",
    "list_traces",
    "prune_traces",
    "reset_profile",
    "upsert_profile",
]
