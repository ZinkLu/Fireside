from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.ids import (
    EntityId,
    ModuleId,
    ModuleVersionId,
    RuleSnapshotId,
    WorldId,
    new_entity_id,
    new_module_id,
    new_module_version_id,
)

from fireside_world.domain.library import WorldSource
from fireside_world.domain.media_references import ContainerMediaReferences
from fireside_world.domain.model import Entity, Origin, TreeNode, World
from fireside_world.domain.modules import (
    Module,
    ModuleCast,
    ModuleContent,
    ModuleVersion,
    ModuleVersionSummary,
    content_fingerprint,
    document_paths,
    module_missing,
)
from fireside_world.domain.ports import (
    EntityRepository,
    ModuleRepository,
    ModuleVersionRepository,
    WorldRepository,
)
from fireside_world.domain.rules import RuleSnapshotRepository, check_rule_id
from fireside_world.domain.world_copy import copy_world_content, remap_cast, remap_file_tree

if TYPE_CHECKING:
    from fireside_world.application.worlds import WorldService

_BASE_ENTITY_KEYS: frozenset[str] = frozenset({"text", "character", "item"})

logger = logging.getLogger(__name__)

_TITLE_LIMIT = 200


def _validate_seats(cast: tuple[ModuleCast, ...] | None, entities: tuple[Entity, ...]) -> None:
    if cast is None:
        return
    active_characters = {entity.id for entity in entities if entity.doc_type == "character"}
    ids = [member.entity_id for member in cast]
    if not set(ids) <= active_characters or len(set(ids)) != len(ids):
        raise ValidationError("Only distinct characters in this module may be seated")


@dataclass(frozen=True, kw_only=True)
class ModuleWorkspace:
    module: Module
    world: World
    entities: tuple[Entity, ...]
    missing: tuple[str, ...]
    latest_version: ModuleVersionSummary | None


class ModuleService(BaseService):
    clock: Clock
    worlds: WorldRepository
    entities: EntityRepository
    modules: ModuleRepository
    module_versions: ModuleVersionRepository
    world_service: WorldService
    rule_snapshots: RuleSnapshotRepository
    media_references: ContainerMediaReferences

    async def _module(self, module_id: ModuleId) -> Module:
        module = await self.modules.get(module_id)
        if module is None:
            raise NotFound("module", module_id)
        return module

    async def get(self, module_id: ModuleId) -> ModuleWorkspace:
        module = await self._module(module_id)
        world = await self.world_service.get_world(module.world_id)
        entities = tuple(await self.entities.list(module.world_id))
        return ModuleWorkspace(
            module=module,
            world=world,
            entities=entities,
            missing=module_missing(module, entities),
            latest_version=await self.module_versions.latest_summary(module_id),
        )

    async def list(self) -> tuple[Module, ...]:
        return tuple(await self.modules.list())

    async def card(self, module: Module) -> tuple[tuple[str, ...], ModuleVersionSummary | None]:
        entities = tuple(await self.entities.list(module.world_id))
        return module_missing(module, entities), await self.module_versions.latest_summary(module.id)

    async def _require_rule(self, rules: str) -> None:
        if rules and not await self.rule_snapshots.rule(check_rule_id(rules)):
            raise NotFound("rule", rules)

    async def create(
        self,
        *,
        title: str,
        source_world_id: WorldId | None = None,
        seed: str = "",
        rules: str | None = None,
        library_world_ids: tuple[WorldId, ...] = (),
    ) -> ModuleWorkspace:
        clean = title.strip()
        if not clean or len(clean) > _TITLE_LIMIT:
            raise ValidationError("Module titles must have 1 to 200 characters", {"field": "title"})
        await self._require_rule(rules or "")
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
        module = Module(
            id=new_module_id(),
            world_id=world.id,
            title=clean,
            seed=seed,
            rules=rules if rules is not None else source.rules if source else "",
            source_world_id=source_world_id,
            sources=sources,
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
        library_world_ids: tuple[WorldId, ...] | None = None,
        cast: tuple[ModuleCast, ...] | None = None,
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

        world = await self.world_service.get_world(module.world_id)
        active_tree = tuple(file_tree) if file_tree is not None else world.file_tree
        entities = tuple(await self.entities.list(module.world_id))

        _validate_seats(cast, entities)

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
        updated = replace(
            module,
            sources=sources,
            title=clean,
            seed=module.seed if seed is None else seed,
            rules=module.rules if rules is None else rules,
            cast=module.cast if cast is None else cast,
            revision=module.revision + 1,
            updated_at=self.clock.now(),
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
        return ModuleContent(
            rule_snapshot_id=snapshot.id if snapshot else None,
            source_world_id=module.source_world_id,
            sources=module.sources,
            title=module.title,
            seed=module.seed,
            rules=module.rules,
            cast=module.cast,
            world_name=world.name,
            world_description=world.description,
            license_note=world.license_note,
            entities=tuple(await self.entities.list(module.world_id)),
            file_tree=world.file_tree,
        )

    async def save_version(
        self, module_id: ModuleId, *, label: str = "", snapshot_id: RuleSnapshotId | None = None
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
            content = replace(content, rule_snapshot_id=snapshot_id)
        fingerprint = content_fingerprint(content)
        latest = workspace.latest_version
        if latest is not None and latest.fingerprint == fingerprint and not label.strip():
            # Load the full version only when returning an existing revision.
            return await self.version(latest.id)
        number = (latest.number if latest else 0) + 1
        version = ModuleVersion(
            id=new_module_version_id(),
            module_id=module_id,
            number=number,
            label=label.strip() or f"Version {number}",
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
        if replace(current, rule_snapshot_id=installed.content.rule_snapshot_id) != installed.content:
            return await self.install(content, origin=origin, label="Sample")
        existing_dirs = document_paths(current.file_tree)
        incoming_dirs = document_paths(content.file_tree)
        existing_by_path = {(*existing_dirs.get(doc.id, ()), doc.name): doc for doc in current.entities}
        existing_by_name = {doc.name: doc for doc in current.entities}
        used_existing: set[EntityId] = set()
        mapping: dict[EntityId, EntityId] = {}
        for doc in content.entities:
            path_key = (*incoming_dirs.get(doc.id, ()), doc.name)
            candidate = existing_by_path.get(path_key) or existing_by_name.get(doc.name)
            old = candidate if candidate is not None and candidate.id not in used_existing else None
            if old is not None:
                used_existing.add(old.id)
            local = replace(doc, id=old.id if old else new_entity_id(), container_id=module.world_id)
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
        await self.modules.save(
            replace(
                module,
                title=content.title,
                seed=content.seed,
                rules=content.rules,
                source_world_id=content.source_world_id,
                sources=content.sources,
                cast=remap_cast(content.cast, mapping),
                revision=module.revision + 1,
                updated_at=self.clock.now(),
            )
        )
        return await self.save_version(module.id, label="Sample", snapshot_id=content.rule_snapshot_id)

    async def install(self, content: ModuleContent, *, origin: Origin, label: str = "") -> ModuleVersion:
        if content.rules:
            check_rule_id(content.rules)
        world = await self.world_service.create_world(
            name=content.world_name or content.title,
            description=content.world_description,
            kind="module",
            origin=origin,
            license_note=content.license_note,
        )
        now = self.clock.now()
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
            cast=remap_cast(content.cast, copied.mapping),
            created_at=now,
            updated_at=now,
        )
        await self.modules.add(module)
        logger.info("module installed id=%s entities=%d", module.id, len(copied.entities))
        return await self.save_version(module.id, label=label, snapshot_id=content.rule_snapshot_id)


__all__ = ["ModuleService", "ModuleWorkspace"]
