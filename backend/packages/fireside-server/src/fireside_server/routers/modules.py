"""Module workspaces and immutable versions."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Response, UploadFile
from fireside_kernel.errors import NotFound, ValidationError
from pydantic import AwareDatetime, BaseModel, Field

from fireside_authoring.service.packages import MAX_PACKAGE_BYTES
from fireside_models.ids import EntityId, MediaAssetId, ModuleId, ModuleVersionId, WorldId
from fireside_models.media import ImageView
from fireside_models.module import FrontPageCard, Module, ModuleVersion, ModuleVersionSummary, ModuleWorkspace
from fireside_models.rule import RuleDocumentSchema
from fireside_models.world import LibraryEntry, TreeNode, World
from fireside_server.container import ServerContainer
from fireside_server.deps import (
    document_collab,
    entity_service,
    game_service,
    get_container,
    media_image_service,
    module_package_service,
    module_service,
    owner_only,
    read,
    write,
)
from fireside_server.dto import EntityOut, body_images, extended

if TYPE_CHECKING:
    from fireside_authoring.service.entities import EntityService
    from fireside_authoring.service.modules import ModuleService
    from fireside_authoring.service.packages import ModulePackageService
    from fireside_editor.collab import DocumentCollab
    from fireside_media.service.images import MediaImageService
    from fireside_play.service.games import GameService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["modules"], dependencies=[Depends(owner_only)])


class ModuleIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    seed: str = ""
    source_world_id: WorldId | None = None
    library_world_ids: tuple[WorldId, ...] = ()
    rules: str | None = Field(default=None, description="Optional rule system identifier")
    cover_ref: MediaAssetId | None = Field(default=None, description="Optional cover image media asset ID")


class ModulePatch(BaseModel):
    expected_revision: int = Field(ge=1)
    library_world_ids: tuple[WorldId, ...] | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    seed: str | None = None
    rules: str | None = Field(default=None, description="Rule system identifier; an empty value removes the binding")
    cover_ref: MediaAssetId | None = Field(
        default=None, description="Cover image media asset ID; null clears the cover when provided"
    )
    clear_cover: bool = False
    file_tree: list[TreeNode] | None = None


class VersionIn(BaseModel):
    label: str = Field(default="", max_length=200)


class ModuleListItem(Module):
    """A module with the count of seated characters its list card shows."""

    seated: int


class ModuleVersionOut(BaseModel):
    """A saved module revision."""

    id: ModuleVersionId
    module_id: ModuleId
    number: int
    label: str
    fingerprint: str
    created_at: AwareDatetime

    @classmethod
    def of(cls, version: ModuleVersion | ModuleVersionSummary) -> ModuleVersionOut:
        return cls(
            id=version.id,
            module_id=version.module_id,
            number=version.number,
            label=version.label,
            fingerprint=version.fingerprint,
            created_at=version.created_at,
        )


class ModuleWorkspaceOut(BaseModel):
    module: Module
    world: World
    #: Document types and attributes provided by the module's rule system.
    rule_schema: RuleDocumentSchema
    cover: ImageView | None = Field(description="The module cover image, if configured")
    #: Unmet requirements for opening a game.
    missing: tuple[str, ...]
    latest_version: ModuleVersionOut | None

    @classmethod
    def of(
        cls, workspace: ModuleWorkspace, rule_schema: RuleDocumentSchema, *, cover: ImageView | None = None
    ) -> ModuleWorkspaceOut:
        latest = workspace.latest_version
        return cls(
            module=workspace.module,
            world=workspace.world,
            rule_schema=rule_schema,
            cover=cover,
            missing=workspace.missing,
            latest_version=ModuleVersionOut.of(latest) if latest else None,
        )


async def _cover_view(images: MediaImageService, cover_ref: MediaAssetId | None) -> ImageView | None:
    if not cover_ref:
        return None
    return (await images.views((cover_ref,))).get(cover_ref)


class ModuleFrontPageOut(BaseModel):
    title: str
    #: The player-facing Markdown body, historically named seed in the lobby response.
    seed: str
    description: str
    cover: ImageView | None
    images: dict[MediaAssetId, ImageView]


def card_cover(card: FrontPageCard, views: dict[str, ImageView]) -> ImageView | None:
    view = views.get(card.cover_ref) if card.cover_ref else None
    return view.model_copy(update={"stage_frame": card.stage_frame}) if view else None


async def module_front_page(
    c: ServerContainer, images: MediaImageService, title: str, body: str, card: FrontPageCard
) -> ModuleFrontPageOut:
    views = await images.views((card.cover_ref,)) if card.cover_ref else {}
    return ModuleFrontPageOut(
        title=title,
        seed=body,
        description=card.description,
        cover=card_cover(card, views),
        images=await body_images(c.repos.media_assets, body),
    )


@router.get("/modules/{module_id}/front-page", operation_id="module_preview_front_page")
async def preview_front_page(
    module_id: ModuleId,
    c: ServerContainer = Depends(get_container),
    modules: ModuleService = Depends(module_service),
    images: MediaImageService = Depends(media_image_service),
    collab: DocumentCollab = Depends(document_collab),
) -> ModuleFrontPageOut:
    await collab.flush_all()
    async with read(c):
        workspace = await modules.get(module_id)
        page, card = await modules.draft_front_page(workspace.module)
        return await module_front_page(c, images, workspace.module.title, page.body_markdown, card)


@router.get("/modules", operation_id="modules_list")
async def list_modules(
    c: ServerContainer = Depends(get_container), modules: ModuleService = Depends(module_service)
) -> list[ModuleListItem]:
    async with read(c):
        return [
            extended(ModuleListItem, module, seated=await modules.seated(module)) for module in await modules.list()
        ]


@router.post("/modules", status_code=201, operation_id="modules_create")
async def create_module(
    body: ModuleIn,
    c: ServerContainer = Depends(get_container),
    modules: ModuleService = Depends(module_service),
    images: MediaImageService = Depends(media_image_service),
    collab: DocumentCollab = Depends(document_collab),
) -> ModuleWorkspaceOut:
    # Barrier: the world snapshots a new module pins include every edit made in live editors.
    await collab.flush_all()
    async with write(c):
        workspace = await modules.create(
            title=body.title,
            source_world_id=body.source_world_id,
            seed=body.seed,
            rules=body.rules,
            cover_ref=body.cover_ref,
            library_world_ids=body.library_world_ids,
        )
        schema = await c.repos.rule_snapshots.document_schema(workspace.module.rules)
        cover = await _cover_view(images, workspace.module.cover_ref)
    return ModuleWorkspaceOut.of(workspace, schema, cover=cover)


@router.get("/modules/{module_id}", operation_id="modules_get")
async def get_module(
    module_id: ModuleId,
    c: ServerContainer = Depends(get_container),
    modules: ModuleService = Depends(module_service),
    images: MediaImageService = Depends(media_image_service),
) -> ModuleWorkspaceOut:
    async with read(c):
        workspace = await modules.get(module_id)
        schema = await c.repos.rule_snapshots.document_schema(workspace.module.rules)
        cover = await _cover_view(images, workspace.module.cover_ref)
        return ModuleWorkspaceOut.of(workspace, schema, cover=cover)


@router.patch("/modules/{module_id}", operation_id="modules_update")
async def update_module(
    module_id: ModuleId,
    body: ModulePatch,
    c: ServerContainer = Depends(get_container),
    modules: ModuleService = Depends(module_service),
    images: MediaImageService = Depends(media_image_service),
    collab: DocumentCollab = Depends(document_collab),
) -> ModuleWorkspaceOut:
    clear_cover = body.clear_cover or ("cover_ref" in body.model_fields_set and body.cover_ref is None)
    if body.library_world_ids is not None or body.rules is not None:
        # Barrier: the world and rule snapshots the module pins include every edit made in live editors.
        await collab.flush_all()
    async with write(c):
        workspace = await modules.update(
            module_id,
            expected_revision=body.expected_revision,
            title=body.title,
            seed=body.seed,
            rules=body.rules,
            cover_ref=body.cover_ref,
            clear_cover=clear_cover,
            library_world_ids=body.library_world_ids,
            file_tree=tuple(body.file_tree) if body.file_tree is not None else None,
        )
        schema = await c.repos.rule_snapshots.document_schema(workspace.module.rules)
        cover = await _cover_view(images, workspace.module.cover_ref)
    return ModuleWorkspaceOut.of(workspace, schema, cover=cover)


@router.delete("/modules/{module_id}", status_code=204, operation_id="modules_delete")
async def delete_module(
    module_id: ModuleId,
    c: ServerContainer = Depends(get_container),
    modules: ModuleService = Depends(module_service),
    games: GameService = Depends(game_service),
) -> Response:
    async with write(c):
        await games.ensure_module_unused(module_id)
        await modules.delete(module_id)
    return Response(status_code=204)


@router.get("/modules/{module_id}/versions", operation_id="modules_versions")
async def list_versions(
    module_id: ModuleId, c: ServerContainer = Depends(get_container), modules: ModuleService = Depends(module_service)
) -> list[ModuleVersionOut]:
    async with read(c):
        return [ModuleVersionOut.of(version) for version in await modules.versions(module_id)]


@router.post("/modules/{module_id}/versions", status_code=201, operation_id="modules_save_version")
async def save_version(
    module_id: ModuleId,
    body: VersionIn,
    c: ServerContainer = Depends(get_container),
    modules: ModuleService = Depends(module_service),
    collab: DocumentCollab = Depends(document_collab),
) -> ModuleVersionOut:
    """Freeze the current content and bound rules."""
    # Barrier: the frozen version includes every edit made in live editors.
    await collab.flush_all()
    async with write(c):
        return ModuleVersionOut.of(await modules.save_version(module_id, label=body.label))


@router.get("/module-versions/{version_id}/package", operation_id="modules_export_package")
async def export_package(
    version_id: ModuleVersionId,
    c: ServerContainer = Depends(get_container),
    packages: ModulePackageService = Depends(module_package_service),
) -> Response:
    async with read(c):
        filename, data = await packages.export(version_id)
    return Response(
        data,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@router.post("/modules/import", status_code=201, operation_id="modules_import_package")
async def import_package(
    file: UploadFile = File(...),
    c: ServerContainer = Depends(get_container),
    packages: ModulePackageService = Depends(module_package_service),
    modules: ModuleService = Depends(module_service),
    images: MediaImageService = Depends(media_image_service),
) -> ModuleWorkspaceOut:
    data = await file.read(MAX_PACKAGE_BYTES + 1)
    if len(data) > MAX_PACKAGE_BYTES:
        raise ValidationError("Module archive exceeds the size limit")
    parsed = await packages.prepare_import(data)
    async with write(c):
        version = await packages.install(parsed)
    async with read(c):
        workspace = await modules.get(version.module_id)
        schema = await c.repos.rule_snapshots.document_schema(workspace.module.rules)
        cover = await _cover_view(images, workspace.module.cover_ref)
        return ModuleWorkspaceOut.of(workspace, schema, cover=cover)


class ReferenceIn(BaseModel):
    snapshot_id: str
    document_id: EntityId
    name: str = ""


@router.get("/modules/{module_id}/resources", operation_id="module_world_resources")
async def module_resources(
    module_id: ModuleId, q: str = "", c: ServerContainer = Depends(get_container)
) -> list[LibraryEntry]:
    async with read(c):
        module = await c.repos.modules.get(module_id)
        if module is None:
            raise NotFound("module", module_id)
        return await c.repos.worlds.search_sources([s.snapshot_id for s in module.sources], q)


@router.get("/modules/{module_id}/resources/{snapshot_id}/{document_id}", operation_id="module_source_document")
async def source_document(
    module_id: ModuleId, snapshot_id: str, document_id: EntityId, c: ServerContainer = Depends(get_container)
) -> EntityOut:
    async with read(c):
        module = await c.repos.modules.get(module_id)
        if module and snapshot_id in {s.snapshot_id for s in module.sources}:
            document = await c.repos.worlds.source_document(snapshot_id, document_id)
            if document:
                imgs = await body_images(c.repos.media_assets, document.body_markdown)
                return EntityOut.of(document, images=imgs)
        raise NotFound("world document", document_id)


@router.post("/modules/{module_id}/references", operation_id="module_reference_document")
async def reference_document(
    module_id: ModuleId,
    body: ReferenceIn,
    c: ServerContainer = Depends(get_container),
    entities: EntityService = Depends(entity_service),
) -> EntityOut:
    async with write(c):
        module = await c.repos.modules.get(module_id)
        if module is None:
            raise NotFound("module", module_id)
        bound = await entities.references.bind(module.world_id, body.snapshot_id, body.document_id, body.name)
        imgs = await body_images(c.repos.media_assets, bound.body_markdown)
        return EntityOut.of(bound, images=imgs)


@router.post("/modules/{module_id}/references/{document_id}/restore", operation_id="module_restore_source")
async def restore_document(
    module_id: ModuleId,
    document_id: EntityId,
    c: ServerContainer = Depends(get_container),
    entities: EntityService = Depends(entity_service),
) -> EntityOut:
    async with write(c):
        module = await c.repos.modules.get(module_id)
        entity = await entities.get_entity(document_id)
        if not module or entity.container_id != module.world_id:
            raise NotFound("module document", document_id)
        restored = await entities.restore_source(document_id)
        imgs = await body_images(c.repos.media_assets, restored.body_markdown)
        return EntityOut.of(restored, images=imgs)
