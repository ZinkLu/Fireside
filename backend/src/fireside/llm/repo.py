"""Gateway persistence contracts."""

from __future__ import annotations

from typing import Protocol

from fireside_kernel.ids import GameId
from fireside_kernel.repositories import Repositories

from fireside_models.llm import UsageAggregate, UsageQuery, UsageRecord


class UsageRepository(Protocol):
    async def add(self, rec: UsageRecord) -> None: ...

    async def aggregate(self, query: UsageQuery) -> UsageAggregate: ...

    async def recent_by_purpose(self, purpose: str, game_id: GameId | None, limit: int) -> list[UsageRecord]: ...

    async def list(self, query: UsageQuery, *, limit: int = 100) -> list[UsageRecord]: ...


class LlmRepos(Repositories, Protocol):
    @property
    def usage(self) -> UsageRepository: ...


__all__ = ["LlmRepos", "UsageRepository"]
