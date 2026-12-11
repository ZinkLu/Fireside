"""Markdown import and export routes."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from fireside_models.ids import EntityId, WorldId
from fireside_models.world import EntryAction, MarkdownFile
from fireside_server.container import ServerContainer
from fireside_server.deps import document_collab, get_container, markdown_import_service, owner_only, read, write

if TYPE_CHECKING:
    from fireside_authoring.service.markdown_import import MarkdownImportService
    from fireside_editor.collab import DocumentCollab

router = APIRouter(tags=["worlds"], dependencies=[Depends(owner_only)])


class MarkdownFileIn(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    text: str


class MarkdownImportIn(BaseModel):
    files: list[MarkdownFileIn] = Field(min_length=1)


class MarkdownImportCommitIn(MarkdownImportIn):
    #: Per-file actions default to creating new documents and skipping existing names.
    actions: dict[str, EntryAction] = Field(default_factory=dict)


class EntryPlanOut(BaseModel):
    filename: str
    name: str
    existing_id: EntityId | None


class MarkdownImportPreviewOut(BaseModel):
    entries: list[EntryPlanOut]


class MarkdownImportOut(BaseModel):
    created: list[EntityId]
    replaced: list[EntityId]
    skipped: list[str]


def _files(body: MarkdownImportIn) -> list[MarkdownFile]:
    return [MarkdownFile(filename=item.filename, text=item.text) for item in body.files]


@router.post("/worlds/{world_id}/entries/markdown/preview", operation_id="markdown_import_preview")
async def preview_markdown_import(
    world_id: WorldId,
    body: MarkdownImportIn,
    c: ServerContainer = Depends(get_container),
    importer: MarkdownImportService = Depends(markdown_import_service),
) -> MarkdownImportPreviewOut:
    async with read(c):
        preview = await importer.preview(world_id, _files(body))
    return MarkdownImportPreviewOut(
        entries=[EntryPlanOut(filename=e.filename, name=e.name, existing_id=e.existing_id) for e in preview.entries],
    )


@router.post("/worlds/{world_id}/entries/markdown", operation_id="markdown_import_commit")
async def commit_markdown_import(
    world_id: WorldId,
    body: MarkdownImportCommitIn,
    c: ServerContainer = Depends(get_container),
    importer: MarkdownImportService = Depends(markdown_import_service),
) -> MarkdownImportOut:
    async with write(c):
        result = await importer.commit(world_id, _files(body), body.actions)
    return MarkdownImportOut(
        created=list(result.created),
        replaced=list(result.replaced),
        skipped=list(result.skipped),
    )


@router.get("/worlds/{world_id}/entries/markdown.zip", operation_id="markdown_export")
async def export_markdown(
    world_id: WorldId,
    c: ServerContainer = Depends(get_container),
    importer: MarkdownImportService = Depends(markdown_import_service),
    collab: DocumentCollab = Depends(document_collab),
) -> Response:
    await collab.flush_container(world_id)
    async with read(c):
        data = await importer.export_zip(world_id)
    return Response(
        data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{world_id}.zip"'},
    )
