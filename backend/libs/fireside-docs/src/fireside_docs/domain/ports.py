"""Document body storage interfaces supporting baseline snapshots and incremental deltas."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from fireside_kernel.ids import EntityId
from fireside_kernel.repositories import Repositories


@dataclass(frozen=True, kw_only=True)
class StoredBody:
    """Persisted Loro snapshot plus any uncompacted incremental updates in arrival order."""

    snapshot: bytes
    updates: tuple[bytes, ...] = ()


class DocumentBodyRepository(Protocol):
    async def load_body(self, entity_id: EntityId) -> StoredBody | None: ...
    async def append_update(self, entity_id: EntityId, update: bytes, markdown: str) -> int: ...
    async def save_snapshot(self, entity_id: EntityId, snapshot: bytes, markdown: str) -> None: ...


class DocsRepos(Repositories, Protocol):
    """Document body repositories."""

    @property
    def document_bodies(self) -> DocumentBodyRepository: ...


__all__ = ["DocsRepos", "DocumentBodyRepository", "StoredBody"]
