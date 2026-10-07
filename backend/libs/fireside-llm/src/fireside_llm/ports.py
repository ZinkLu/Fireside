"""本包需要的持久化端口（store 实现：``fireside_store.repos.llm``）。"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from fireside_kernel.ids import ChannelId
from fireside_kernel.repositories import Repositories

from fireside_llm.types import UsageAggregate, UsageQuery, UsageRecord


class UsageRepository(Protocol):
    async def add(self, rec: UsageRecord) -> None: ...

    async def aggregate(self, query: UsageQuery) -> UsageAggregate: ...

    async def recent_by_purpose(self, purpose: str, channel_id: ChannelId | None, limit: int) -> list[UsageRecord]: ...

    async def list(self, query: UsageQuery, *, limit: int = 100) -> list[UsageRecord]: ...


class EmbeddingCacheRepository(Protocol):
    async def get_many(self, keys: Sequence[tuple[str, str]]) -> dict[tuple[str, str], list[float]]: ...

    async def put_many(self, items: Sequence[tuple[str, str, list[float]]]) -> None: ...


class LlmRepos(Repositories, Protocol):
    @property
    def usage(self) -> UsageRepository: ...
    @property
    def embedding_cache(self) -> EmbeddingCacheRepository: ...


__all__ = ["EmbeddingCacheRepository", "LlmRepos", "UsageRepository"]
