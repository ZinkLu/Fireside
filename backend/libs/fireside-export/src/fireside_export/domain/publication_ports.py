"""作品持久化与取用的端口，避免 export 依赖导入和推演实现。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from fireside_kernel.ids import WorkId, WorkVersionId
from fireside_kernel.repositories import Repositories

from fireside_export.domain.ports import ArtifactStore
from fireside_export.domain.publication import Work, WorkUse, WorkVersion


class WorkRepository(Protocol):
    async def add(self, work: Work) -> None: ...
    async def get(self, work_id: WorkId) -> Work | None: ...
    async def touch(self, work_id: WorkId, when: datetime) -> None: ...
    async def all(self) -> Sequence[Work]: ...


class WorkVersionRepository(Protocol):
    async def add(self, version: WorkVersion) -> None: ...
    async def get(self, version_id: WorkVersionId) -> WorkVersion | None: ...
    async def for_work(self, work_id: WorkId) -> Sequence[WorkVersion]: ...
    async def withdraw(self, version: WorkVersion) -> None: ...


class PublicationArtifactStore(ArtifactStore, Protocol):
    """独立 publications/ 目录，不随 ExportJob 清理。"""


class WorkInstaller(Protocol):
    async def install(self, version: WorkVersion, bundle: bytes, *, title: str | None = None) -> WorkUse: ...


class PublicationRepos(Repositories, Protocol):
    @property
    def works(self) -> WorkRepository: ...
    @property
    def work_versions(self) -> WorkVersionRepository: ...
