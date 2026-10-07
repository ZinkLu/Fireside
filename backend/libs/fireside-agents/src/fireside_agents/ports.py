"""agents 的端口（20-agents.md §4.1 / §6）。实现都在上层：``rehearsal`` 实现两种镜头，``store`` 实现仓储。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from fireside_kernel.ids import ActId, AgentProfileId, AgentTraceId, ChannelId, EntityId, RunId, SeatId
from fireside_kernel.repositories import Repositories

from fireside_agents.model import AgentProfile, AgentTemplate, AgentTrace


class SeatLens(Protocol):
    """角色视角的只读镜头（INV-1）：实现只能经 ``channel.visible_events`` 与 ``world.facts_known`` 取数。"""

    seat_id: SeatId
    entity_id: EntityId
    name: str

    async def recall(self, query: str, limit: int = 6) -> list[str]:
        """本席位可见事件中与 query 相关的若干条（每条一行）。"""
        ...

    async def known_about(self, name: str, limit: int = 8) -> list[str]:
        """本角色知晓的、提到这个名字的设定陈述。"""
        ...

    async def surroundings(self) -> str:
        """场次与在场者（公开信息）。"""
        ...

    async def recent_inner(self, limit: int = 3) -> list[str]:
        """本角色在这条线上最近的内心独白（旧 → 新）。"""
        ...


class AuthorLens(Protocol):
    """作者视角的只读镜头：导演 / 总结 / 方向助手 / 驱动席用。"""

    async def seat_profile(self, name: str) -> str:
        """某个角色的档案摘要（含驱动席专用的 play_notes）。"""
        ...

    async def search_facts(self, query: str, limit: int = 8) -> list[str]:
        """此刻作数的设定中与 query 相关的若干条（``[fact_id] 陈述``）。"""
        ...


class ProfileSource(Protocol):
    """宿主每次构造实例都读一次档案（改了立刻生效）。只读，不开事务。"""

    async def get(self, channel_id: ChannelId, role: str, seat_id: SeatId | None = None) -> AgentProfile | None: ...


class TemplateSource(Protocol):
    """宿主每次构造实例都读一次角色模板（设置页改了立刻生效）。没存过 → None（用内置缺省）。"""

    async def get(self, role: str) -> AgentTemplate | None: ...


class TraceSink(Protocol):
    """写一条调用记录（实现自己开短写事务；模型调用此时已经结束）。"""

    async def record(self, trace: AgentTrace) -> None: ...


class AgentProfileRepository(Protocol):
    async def get(self, profile_id: AgentProfileId) -> AgentProfile | None: ...

    async def find(self, channel_id: ChannelId, role: str, seat_id: SeatId | None = None) -> AgentProfile | None: ...

    async def by_channel(self, channel_id: ChannelId) -> Sequence[AgentProfile]: ...

    async def upsert(self, profile: AgentProfile) -> AgentProfile: ...

    async def delete(self, profile_id: AgentProfileId) -> bool: ...


class AgentTraceRepository(Protocol):
    async def add(self, trace: AgentTrace) -> None: ...

    async def get(self, trace_id: AgentTraceId) -> AgentTrace | None: ...

    async def list(
        self,
        *,
        channel_id: ChannelId | None = None,
        run_id: RunId | None = None,
        act_id: ActId | None = None,
        seat_id: SeatId | None = None,
        limit: int = 50,
    ) -> Sequence[AgentTrace]: ...

    async def prune(self, before: datetime) -> int: ...


class ChannelLookup(Protocol):
    async def get(self, channel_id: ChannelId) -> ChannelRef | None: ...


class SeatLookup(Protocol):
    async def get(self, seat_id: SeatId) -> SeatRef | None: ...

    async def by_channel(self, channel_id: ChannelId) -> Sequence[SeatRef]: ...


class ChannelRef(Protocol):
    """agents 只用到剧本的 id（存在性检查）。"""

    @property
    def id(self) -> ChannelId: ...


class SeatRef(Protocol):
    """agents 只用到席位的这几项（channel 的 ``Seat`` 结构化满足）。"""

    @property
    def id(self) -> SeatId: ...

    @property
    def channel_id(self) -> ChannelId: ...

    @property
    def role(self) -> str: ...


class TemplateSettings(Protocol):
    """settings 键值表里角色模板的读写（``fireside_store`` 的 settings 仓储结构化满足）。"""

    async def get_model(self, key: str, model: type[AgentTemplate]) -> AgentTemplate | None: ...
    async def put_model(self, key: str, value: AgentTemplate) -> None: ...
    async def delete(self, key: str) -> bool: ...


class AgentsRepos(Repositories, Protocol):
    """档案用例需要的仓储（``fireside_store.SqlRepositories`` 结构化满足）。"""

    @property
    def agent_profiles(self) -> AgentProfileRepository: ...

    @property
    def agent_traces(self) -> AgentTraceRepository: ...

    @property
    def channels(self) -> ChannelLookup: ...

    @property
    def seats(self) -> SeatLookup: ...
    @property
    def settings(self) -> TemplateSettings: ...


__all__ = [
    "AgentProfileRepository",
    "AgentTraceRepository",
    "AgentsRepos",
    "ChannelLookup",
    "ChannelRef",
    "SeatLookup",
    "SeatRef",
    "AuthorLens",
    "ProfileSource",
    "SeatLens",
    "TemplateSettings",
    "TemplateSource",
    "TraceSink",
]
