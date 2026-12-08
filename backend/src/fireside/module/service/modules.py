from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from fireside_docs.document import markdown_excerpt
from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError

from fireside.models.ids import (
    EntityId,
    MediaAssetId,
    ModuleId,
    ModuleVersionId,
    RuleSnapshotId,
    WorldId,
    new_entity_id,
    new_module_id,
    new_module_version_id,
)
from fireside.models.module import (
    FrontPageCard,
    Module,
    ModuleContent,
    ModuleVersion,
    ModuleVersionSummary,
    ModuleWorkspace,
)
from fireside.models.rule import check_rule_id
from fireside.models.world import Entity, Origin, TreeNode, WorldSource, document_paths
from fireside.module.content import content_fingerprint, legacy_front_page, module_missing, seated_count
from fireside.store.repos.media import MediaAssetRepository
from fireside.store.repos.modules import ModuleRepository, ModuleVersionRepository
from fireside.store.repos.rules import RuleRepository
from fireside.store.repos.world import EntityRepository, WorldRepository
from fireside.world.copy import copy_world_content, remap_file_tree

if TYPE_CHECKING:
    from fireside.world.service.entities import EntityService
    from fireside.world.service.worlds import WorldService

_BASE_ENTITY_KEYS: frozenset[str] = frozenset({"text", "character", "item"})

logger = logging.getLogger(__name__)

_TITLE_LIMIT = 200


class ModuleService(BaseService):
    clock: Clock
    worlds: WorldRepository
    entities: EntityRepository
    modules: ModuleRepository
    module_versions: ModuleVersionRepository
    world_service: WorldService
    entity_service: EntityService
    rule_snapshots: RuleRepository
    media_references: MediaAssetRepository

    async def _module(self, module_id: ModuleId) -> Module:
        module = await self.modules.get(module_id)
        if module is None:
            raise NotFound("module", module_id)
        return module

    async def get(self, module_id: ModuleId) -> ModuleWorkspace:
        module = await self._module(module_id)
        world = await self.world_service.get_world(module.world_id)
        missing, latest = await self.card(module)
        return ModuleWorkspace(
            module=module,
            world=world,
            missing=missing,
            latest_version=latest,
        )

    async def list(self) -> tuple[Module, ...]:
        return tuple(await self.modules.list())

    async def seated(self, module: Module) -> int:
        """How many characters of the module's own world hold a seat."""
        return seated_count(await self.entities.directory(module.world_id))

    async def card(self, module: Module) -> tuple[tuple[str, ...], ModuleVersionSummary | None]:
        entities = await self.entities.directory(module.world_id)
        return module_missing(entities), await self.module_versions.latest_summary(module.id)

    async def _require_rule(self, rules: str) -> None:
        if rules and not await self.rule_snapshots.rule(check_rule_id(rules)):
            raise NotFound("rule", rules)

    async def draft_front_page(self, module: Module) -> tuple[Entity, FrontPageCard]:
        page = await self.entity_service.get_entity(module.front_page_id)
        return page, await self._front_page_card(page)

    async def published_card(
        self, version_id: ModuleVersionId, *, legacy_catalog: str = ""
    ) -> tuple[str, FrontPageCard]:
        return await self.module_versions.card(version_id, legacy_catalog=legacy_catalog)

    async def _front_page_card(self, page: Entity) -> FrontPageCard:
        cover_ref = MediaAssetId(page.avatar_ref) if page.avatar_ref else None
        asset = await self.media_references.get(cover_ref) if cover_ref else None
        return FrontPageCard(
            description=markdown_excerpt(page.body_markdown),
            cover_ref=cover_ref,
            stage_frame=asset.stage_frame if asset else None,
        )

    async def create(
        self,
        *,
        title: str,
        source_world_id: WorldId | None = None,
        seed: str = "",
        rules: str | None = None,
        cover_ref: MediaAssetId | None = None,
        library_world_ids: tuple[WorldId, ...] = (),
    ) -> ModuleWorkspace:
        clean = title.strip()
        if not clean or len(clean) > _TITLE_LIMIT:
            raise ValidationError("Module titles must have 1 to 200 characters", {"field": "title"})
        await self._require_rule(rules or "")
        await self.media_references.require_image(cover_ref, field="cover_ref")
        source = await self.world_service.get_world(source_world_id) if source_world_id else None
        world = await self.world_service.create_world(
            name=clean,
            description=source.description if source else "",
            kind="module",
            origin=Origin(kind="forked", source_ref=source.id) if source else None,
            license_note=source.license_note if source else None,
        )
        source_ids = (source_world_id, *library_world_ids) if source_world_id else library_world_ids
        sources = tuple([await self.world_service.pin(wid) for wid in dict.fromkeys(source_ids)])
        now = self.clock.now()
        page = await self.entity_service.create_entity(
            world.id, name="Title Page", avatar_ref=cover_ref, body_markdown=""
        )
        module = Module(
            id=new_module_id(),
            world_id=world.id,
            title=clean,
            seed=seed,
            rules=rules if rules is not None else source.rules if source else "",
            source_world_id=source_world_id,
            sources=sources,
            front_page_id=page.id,
            created_at=now,
            updated_at=now,
        )
        await self.modules.add(module)
        logger.info("module created id=%s source=%s", module.id, source_world_id)
        return await self.get(module.id)

    async def update(
        self,
        module_id: ModuleId,
        *,
        expected_revision: int,
        title: str | None = None,
        seed: str | None = None,
        rules: str | None = None,
        cover_ref: MediaAssetId | None = None,
        clear_cover: bool = False,
        library_world_ids: tuple[WorldId, ...] | None = None,
        file_tree: tuple[TreeNode, ...] | None = None,
    ) -> ModuleWorkspace:
        module = await self._module(module_id)
        if module.revision != expected_revision:
            raise PreconditionFailed(
                ErrorCode.E_AUTHORING_CONFLICT, "Module changed since review", {"revision": module.revision}
            )
        clean = title.strip() if title is not None else module.title
        if not clean or len(clean) > _TITLE_LIMIT:
            raise ValidationError("Module titles must have 1 to 200 characters", {"field": "title"})
        await self._require_rule(rules or "")
        if clear_cover or cover_ref is not None:
            await self.entity_service.update_entity(
                module.front_page_id, avatar_ref=cover_ref, clear_avatar=clear_cover
            )

        world = await self.world_service.get_world(module.world_id)
        active_tree = tuple(file_tree) if file_tree is not None else world.file_tree
        entities = tuple(await self.entities.list(module.world_id))

        sources = module.sources
        if library_world_ids is not None:
            source_ids = (module.source_world_id, *library_world_ids) if module.source_world_id else library_world_ids
            retained = {s.world_id: s for s in sources}
            selected: list[WorldSource] = []
            for wid in dict.fromkeys(source_ids):
                selected.append(retained[wid] if wid in retained else await self.world_service.pin(wid))
            pins = {s.snapshot_id for s in selected}
            if any(e.source and e.source.snapshot_id not in pins for e in entities):
                raise ValidationError("Remove this world's document references before removing the world")
            sources = tuple(selected)
        updated = module.model_copy(
            update={
                "sources": sources,
                "title": clean,
                "seed": module.seed if seed is None else seed,
                "rules": module.rules if rules is None else rules,
                "revision": module.revision + 1,
                "updated_at": self.clock.now(),
            }
        )
        await self.modules.save(updated)
        if title is not None or file_tree is not None:
            await self.world_service.update_world(
                module.world_id,
                name=clean if title is not None else None,
                file_tree=active_tree if file_tree is not None else None,
            )
        logger.info("module updated id=%s revision=%d", module_id, updated.revision)
        return await self.get(module_id)

    async def delete(self, module_id: ModuleId) -> None:
        module = await self._module(module_id)
        await self.media_references.check_container_deletion(module.world_id)
        await self.modules.delete(module_id)
        await self.worlds.delete(module.world_id)
        logger.info("module deleted id=%s", module_id)

    async def content(self, module_id: ModuleId) -> ModuleContent:
        module = await self._module(module_id)
        world = await self.world_service.get_world(module.world_id)
        snapshot = await self.rule_snapshots.active(module.rules) if module.rules else None
        if module.rules and snapshot is None:
            raise NotFound("rule", module.rules)
        entities = tuple(await self.entities.list(module.world_id))
        page = next(doc for doc in entities if doc.id == module.front_page_id)
        return ModuleContent(
            rule_snapshot_id=snapshot.id if snapshot else None,
            source_world_id=module.source_world_id,
            sources=module.sources,
            title=module.title,
            seed=module.seed,
            rules=module.rules,
            world_name=world.name,
            world_description=world.description,
            license_note=world.license_note,
            cover_ref=module.cover_ref,
            front_page_id=page.id,
            front_page_card=await self._front_page_card(page),
            entities=entities,
            file_tree=world.file_tree,
        )

    async def save_version(
        self,
        module_id: ModuleId,
        *,
        label: str = "",
        snapshot_id: RuleSnapshotId | None = None,
        force: bool = False,
    ) -> ModuleVersion:
        workspace = await self.get(module_id)
        if workspace.missing:
            raise ValidationError(
                "Module is incomplete: " + ", ".join(workspace.missing), {"missing": list(workspace.missing)}
            )
        content = await self.content(module_id)
        if snapshot_id:
            snapshot = await self.rule_snapshots.get(snapshot_id)
            if snapshot is None or snapshot.system != content.rules:
                raise ValidationError("Install the rule snapshot required by this module version")
            content = content.model_copy(update={"rule_snapshot_id": snapshot_id})
        fingerprint = content_fingerprint(content)
        latest = workspace.latest_version
        clean_label = label.strip()
        if not force and latest is not None and latest.fingerprint == fingerprint and not clean_label:
            # Load the full version only when returning an existing revision.
            return await self.version(latest.id)
        number = (latest.number if latest else 0) + 1
        version = ModuleVersion(
            id=new_module_version_id(),
            module_id=module_id,
            number=number,
            label=clean_label,
            fingerprint=fingerprint,
            content=content,
            created_at=self.clock.now(),
        )
        await self.module_versions.add(version)
        logger.info("module version saved module=%s version=%s number=%d", module_id, version.id, number)
        return version

    async def versions(self, module_id: ModuleId) -> tuple[ModuleVersionSummary, ...]:
        await self._module(module_id)
        return tuple(await self.module_versions.for_module_summaries(module_id))

    async def version(self, version_id: ModuleVersionId) -> ModuleVersion:
        version = await self.module_versions.get(version_id)
        if version is None:
            raise NotFound("module_version", version_id)
        return version

    async def _sync_sample_doc(self, old: Entity | None, local: Entity) -> None:
        if old is None:
            await self.world_service.copy_document(local)
            return
        effective = local
        if local.source and not local.source.overridden:
            original = await self.worlds.source_document(local.source.snapshot_id, local.source.document_id)
            if original is None:
                raise ValidationError("Bundled sample is missing a source document")
            effective = original
        await self.world_service.bodies.replace(old, effective.body_markdown, resolve_links=False)
        await self.entities.save(local)

    async def upgrade_sample(self, previous: ModuleVersionId, content: ModuleContent, origin: Origin) -> ModuleVersion:
        """Update an untouched sample in place. Preserve a customized draft as an independent module."""
        installed = await self.version(previous)
        module = await self._module(installed.module_id)
        current = await self.content(module.id)
        baseline = installed.content
        if baseline.front_page_id is None:
            # The migration added a document to the draft without changing the frozen factory version.
            baseline = legacy_front_page(baseline, module.world_id, module.front_page_id)
            if current.front_page_card and current.front_page_card.stage_frame:
                # Old releases did not record the cover framing to compare against a manual draft crop.
                return await self.install(content, origin=origin)
            current = current.model_copy(update={"front_page_card": None})
        if current.model_copy(update={"rule_snapshot_id": installed.content.rule_snapshot_id}) != baseline:
            return await self.install(content, origin=origin)
        if content.front_page_id is None:
            content = legacy_front_page(content, module.world_id, new_entity_id())
        existing_dirs = document_paths(current.file_tree)
        incoming_dirs = document_paths(content.file_tree)
        other_docs = [doc for doc in current.entities if doc.id != module.front_page_id]
        existing_by_path = {(*existing_dirs.get(doc.id, ()), doc.name): doc for doc in other_docs}
        existing_by_name = {doc.name: doc for doc in other_docs}
        used_existing: set[EntityId] = set()
        mapping: dict[EntityId, EntityId] = {}
        for doc in content.entities:
            path_key = (*incoming_dirs.get(doc.id, ()), doc.name)
            candidate = (
                current.entity(module.front_page_id)
                if doc.id == content.front_page_id
                else existing_by_path.get(path_key) or existing_by_name.get(doc.name)
            )
            old = candidate if candidate is not None and candidate.id not in used_existing else None
            if old is not None:
                used_existing.add(old.id)
            local = doc.model_copy(update={"id": old.id if old else new_entity_id(), "container_id": module.world_id})
            mapping[doc.id] = local.id
            await self._sync_sample_doc(old, local)
        for old in current.entities:
            if old.id not in used_existing:
                await self.entities.delete(old.id)
        await self.world_service.update_world(
            module.world_id,
            name=content.world_name,
            description=content.world_description,
            license_note=content.license_note,
            file_tree=remap_file_tree(content.file_tree, mapping),
        )
        await self.media_references.require_image(content.cover_ref, field="cover_ref")
        await self.modules.save(
            module.model_copy(
                update={
                    "title": content.title,
                    "seed": content.seed,
                    "rules": content.rules,
                    "source_world_id": content.source_world_id,
                    "sources": content.sources,
                    "revision": module.revision + 1,
                    "updated_at": self.clock.now(),
                }
            )
        )
        return await self.save_version(module.id, snapshot_id=content.rule_snapshot_id, force=True)

    async def install(self, content: ModuleContent, *, origin: Origin, label: str = "") -> ModuleVersion:
        if content.rules:
            check_rule_id(content.rules)
        await self.media_references.require_image(content.cover_ref, field="cover_ref")
        world = await self.world_service.create_world(
            name=content.world_name or content.title,
            description=content.world_description,
            kind="module",
            origin=origin,
            license_note=content.license_note,
        )
        now = self.clock.now()
        page_id = content.front_page_id
        if page_id is None:
            page_id = new_entity_id()
            content = legacy_front_page(content, world.id, page_id)
        copied = copy_world_content(content.entities, world.id)
        for entity in copied.entities:
            await self.world_service.copy_document(entity)
        if content.file_tree:
            next_tree = remap_file_tree(content.file_tree, copied.mapping)
            await self.world_service.update_world(world.id, file_tree=next_tree)
        else:
            await self.world_service.bodies.sync_container_links(world.id)
        module = Module(
            id=new_module_id(),
            world_id=world.id,
            title=content.title,
            seed=content.seed,
            rules=content.rules,
            source_world_id=content.source_world_id,
            sources=content.sources,
            front_page_id=copied.mapping[page_id],
            created_at=now,
            updated_at=now,
        )
        await self.modules.add(module)
        logger.info("module installed id=%s entities=%d", module.id, len(copied.entities))
        return await self.save_version(module.id, label=label, snapshot_id=content.rule_snapshot_id)


__all__ = [
    "ModuleService",
]
