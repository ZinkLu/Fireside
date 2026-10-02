"""agents 的端口（20-agents.md §4.1 / §6）。实现都在上层：``rehearsal`` 实现两种镜头，``store`` 实现仓储。"""

from __future__ import annotations

from typing import Protocol

from fireside_agents.model import AgentProfile, AgentTrace


class SeatLens(Protocol):
    """角色视角的只读镜头（INV-1）：实现只能经 ``channel.visible_events`` 与 ``world.facts_known`` 取数。"""

    seat_id: str
    entity_id: str
    name: str

    def recall(self, query: str, limit: int = 6) -> list[str]:
        """本席位可见事件中与 query 相关的若干条（每条一行）。"""
        ...

    def known_about(self, name: str, limit: int = 8) -> list[str]:
        """本角色知晓的、提到这个名字的设定陈述。"""
        ...

    def surroundings(self) -> str:
        """场次与在场者（公开信息）。"""
        ...

    def recent_inner(self, limit: int = 3) -> list[str]:
        """本角色在这条线上最近的内心独白（旧 → 新）。"""
        ...


class AuthorLens(Protocol):
    """作者视角的只读镜头：导演 / 总结 / 方向助手 / 驱动席用。"""

    def seat_profile(self, name: str) -> str:
        """某个角色的档案摘要（含驱动席专用的 play_notes）。"""
        ...

    def search_facts(self, query: str, limit: int = 8) -> list[str]:
        """此刻作数的设定中与 query 相关的若干条（``[fact_id] 陈述``）。"""
        ...


class ProfileSource(Protocol):
    def get(self, channel_id: str, role: str, seat_id: str | None = None) -> AgentProfile | None: ...


class TraceSink(Protocol):
    def record(self, trace: AgentTrace) -> None: ...


class AgentProfileRepository(Protocol):
    def get(self, profile_id: str) -> AgentProfile | None: ...

    def find(self, channel_id: str, role: str, seat_id: str | None = None) -> AgentProfile | None: ...

    def by_channel(self, channel_id: str) -> list[AgentProfile]: ...

    def upsert(self, profile: AgentProfile) -> AgentProfile: ...

    def delete(self, profile_id: str) -> bool: ...


class AgentTraceRepository(Protocol):
    def add(self, trace: AgentTrace) -> None: ...

    def get(self, trace_id: str) -> AgentTrace | None: ...

    def list(
        self,
        *,
        channel_id: str | None = None,
        run_id: str | None = None,
        act_id: str | None = None,
        seat_id: str | None = None,
        limit: int = 50,
    ) -> list[AgentTrace]: ...

    def prune(self, before_iso: str) -> int: ...


class AgentsUow(Protocol):
    agent_profiles: AgentProfileRepository
    agent_traces: AgentTraceRepository
    seats: object
    channels: object

    def commit(self) -> None: ...

    def collect(self, event: object) -> None: ...


__all__ = [
    "AgentProfileRepository",
    "AgentTraceRepository",
    "AgentsUow",
    "AuthorLens",
    "ProfileSource",
    "SeatLens",
    "TraceSink",
]
