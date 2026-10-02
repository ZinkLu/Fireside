"""本包需要的持久化端口（store 实现：``fireside_store.repos.llm``）。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Protocol

from fireside_llm.types import UsageAggregate, UsageRecord


class UsageRepository(Protocol):
    def add(self, rec: UsageRecord) -> None: ...

    def aggregate(self, **filters: Any) -> UsageAggregate: ...

    def sum_by_run(self, run_id: str) -> UsageAggregate: ...

    def recent_by_purpose(self, purpose: str, channel_id: str | None, limit: int) -> list[UsageRecord]: ...

    def list(self, *, limit: int = 100, **filters: Any) -> list[UsageRecord]: ...


class EmbeddingCacheRepository(Protocol):
    def get_many(self, keys: Sequence[tuple[str, str]]) -> dict[tuple[str, str], list[float]]: ...

    def put_many(self, items: Sequence[tuple[str, str, list[float]]]) -> None: ...


class LedgerUnitOfWork(Protocol):
    usage: UsageRepository
    embedding_cache: EmbeddingCacheRepository

    def collect(self, event: Any) -> None: ...

    def commit(self) -> None: ...

    def __enter__(self) -> LedgerUnitOfWork: ...

    def __exit__(self, *exc: object) -> None: ...


UsageFilters = dict[str, str | datetime | None]
