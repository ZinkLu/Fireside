"Persistence interfaces for role templates and traces."

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from fireside_kernel.ids import AgentTraceId, GameId, SeatId
from fireside_kernel.repositories import Repositories

from fireside_agents.model import AgentTemplate, AgentTrace


class TemplateSource(Protocol):
    "Source for the current role template."

    async def get(self, role: str) -> AgentTemplate | None: ...


class TraceSink(Protocol):
    "Persistence target for completed traces."

    async def record(self, trace: AgentTrace) -> None: ...


class AgentTraceRepository(Protocol):
    async def add(self, trace: AgentTrace) -> None: ...

    async def get(self, trace_id: AgentTraceId) -> AgentTrace | None: ...

    async def for_game(self, game_id: GameId) -> Sequence[AgentTrace]:
        "List traces for this game."
        ...

    async def list(
        self, *, game_id: GameId | None = None, seat_id: SeatId | None = None, limit: int = 50
    ) -> Sequence[AgentTrace]: ...

    async def prune(self, before: datetime) -> int: ...


class TemplateSettings(Protocol):
    "Typed access to persisted role settings."

    async def get_model(self, key: str, model: type[AgentTemplate]) -> AgentTemplate | None: ...
    async def put_model(self, key: str, value: AgentTemplate) -> None: ...
    async def delete(self, key: str) -> bool: ...


class AgentsRepos(Repositories, Protocol):
    "Repositories required by agent services."

    @property
    def agent_traces(self) -> AgentTraceRepository: ...

    @property
    def settings(self) -> TemplateSettings: ...


__all__ = ["AgentTraceRepository", "AgentsRepos", "TemplateSettings", "TemplateSource", "TraceSink"]
