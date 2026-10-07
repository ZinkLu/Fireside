"""工作空间作品、不可变版本、固定公开阅读与独立取用。"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends
from fireside_export.application.publications import PublicationService
from fireside_export.domain.publication import Work, WorkSource, WorkUse
from fireside_kernel.ids import ActId, BranchId, ChannelId, WorkId, WorkVersionId, WorldId
from pydantic import BaseModel, ConfigDict, Field

from fireside_server.container import Container
from fireside_server.deps import View, author_view, get_container, read, write

router = APIRouter(tags=["publications"])


async def publication_service(c: Container = Depends(get_container)) -> PublicationService:
    return await c.load(PublicationService)


class SourceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    world_id: WorldId | None = None
    branch_id: BranchId | None = None
    to_act_id: ActId | None = None

    def source(self) -> WorkSource:
        return WorkSource(world_id=self.world_id, branch_id=self.branch_id, to_act_id=self.to_act_id)


class WorkIn(SourceIn):
    kind: Literal["module", "script"]
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=10000)


class UseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=1, max_length=200)


class VersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: WorkVersionId
    work_id: WorkId
    number: int
    status: Literal["published", "withdrawn"]
    created_at: datetime
    withdrawn_at: datetime | None
    world_id: WorldId
    branch_id: BranchId | None
    to_act_id: ActId | None
    acts_count: int


class WorkOut(BaseModel):
    id: WorkId
    kind: Literal["module", "script"]
    title: str
    description: str
    created_at: datetime
    updated_at: datetime
    versions_count: int
    latest_version_id: WorkVersionId | None
    latest_version_number: int | None


class CreatedOut(BaseModel):
    work: WorkOut
    version: VersionOut


class WorkDetailOut(BaseModel):
    work: WorkOut
    versions: list[VersionOut]


class ReadingOut(BaseModel):
    format: Literal["markdown"] = "markdown"
    content: str


class VersionDetailOut(CreatedOut):
    reading: ReadingOut


class UseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    world_id: WorldId
    channel_id: ChannelId
    branch_id: BranchId
    act_id: ActId
    source_version_id: WorkVersionId


async def _work_out(service: PublicationService, work: Work) -> WorkOut:
    versions = await service.work_versions.for_work(work.id)
    latest = next((version for version in versions if version.status == "published"), None)
    return WorkOut(
        id=work.id,
        kind=work.kind,
        title=work.title,
        description=work.description,
        created_at=work.created_at,
        updated_at=work.updated_at,
        versions_count=len(versions),
        latest_version_id=latest.id if latest else None,
        latest_version_number=latest.number if latest else None,
    )


@router.get("/works", operation_id="publications_list")
async def list_works(
    c: Container = Depends(get_container),
    service: PublicationService = Depends(publication_service),
    _: View = Depends(author_view),
) -> list[WorkOut]:
    async with read(c):
        return [await _work_out(service, work) for work in await service.works.all()]


@router.post("/works", status_code=201, operation_id="publications_create")
async def create_work(
    body: WorkIn,
    c: Container = Depends(get_container),
    service: PublicationService = Depends(publication_service),
    _: View = Depends(author_view),
) -> CreatedOut:
    async with write(c):
        work, version = await service.create_work(
            kind=body.kind, title=body.title, description=body.description, source=body.source()
        )
        return CreatedOut(work=await _work_out(service, work), version=VersionOut.model_validate(version))


@router.get("/works/{work_id}", operation_id="publications_work_get")
async def get_work(
    work_id: WorkId,
    c: Container = Depends(get_container),
    service: PublicationService = Depends(publication_service),
    _: View = Depends(author_view),
) -> WorkDetailOut:
    async with read(c):
        work = await service.get_work(work_id)
        return WorkDetailOut(
            work=await _work_out(service, work),
            versions=[VersionOut.model_validate(version) for version in await service.work_versions.for_work(work_id)],
        )


@router.post("/works/{work_id}/versions", status_code=201, operation_id="publications_version_create")
async def publish_version(
    work_id: WorkId,
    body: SourceIn,
    c: Container = Depends(get_container),
    service: PublicationService = Depends(publication_service),
    _: View = Depends(author_view),
) -> VersionOut:
    async with write(c):
        return VersionOut.model_validate(await service.publish_version(work_id, body.source()))


@router.get("/work-versions/{version_id}", operation_id="publications_version_get")
async def get_version(
    version_id: WorkVersionId,
    c: Container = Depends(get_container),
    service: PublicationService = Depends(publication_service),
    _: View = Depends(author_view),
) -> VersionDetailOut:
    async with read(c):
        version = await service.get_version(version_id)
        return VersionDetailOut(
            work=await _work_out(service, await service.get_work(version.work_id)),
            version=VersionOut.model_validate(version),
            reading=ReadingOut(content=await service.read_version(version_id)),
        )


@router.post("/work-versions/{version_id}/withdraw", operation_id="publications_withdraw")
async def withdraw(
    version_id: WorkVersionId,
    c: Container = Depends(get_container),
    service: PublicationService = Depends(publication_service),
    _: View = Depends(author_view),
) -> VersionOut:
    async with write(c):
        return VersionOut.model_validate(await service.withdraw(version_id))


@router.post("/work-versions/{version_id}/use", status_code=201, operation_id="publications_use")
async def use(
    version_id: WorkVersionId,
    body: UseIn | None = None,
    c: Container = Depends(get_container),
    service: PublicationService = Depends(publication_service),
    _: View = Depends(author_view),
) -> UseOut:
    async with write(c):
        result: WorkUse = await service.use(version_id, title=body.title if body else None)
        return UseOut.model_validate(result)
