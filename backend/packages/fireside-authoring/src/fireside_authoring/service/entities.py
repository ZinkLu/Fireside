"""Document metadata, folder-scoped naming, entityId links and explicit public summaries."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from typing import TYPE_CHECKING

from fireside_docs.document import DocumentNode, bind_document_links, rename_document_links
from fireside_docs.wiki_grammar import attribute_targets, rename_attribute_links
from fireside_ioc import BaseService
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.text import normalize_name
from pydantic import JsonValue

from fireside_authoring.service.references import WorldReferenceService, build_link_catalog, validate_names
from fireside_authoring.table_ui import validate_cards
from fireside_models.ids import EntityId, MediaAssetId, WorldId, new_entity_id
from fireside_models.rule import DocumentTypeSchema, RuleDocumentSchema, base_world_schema
from fireside_models.world import SPECIAL_DOC_TYPES, DocumentMeta, Entity, TableUiMeta, TreeNode, document_paths
from fireside_store.repos.media import MediaAssetRepository
from fireside_store.repos.modules import ModuleRepository
from fireside_store.repos.rules import RuleRepository
from fireside_store.repos.world import EntityRepository, WorldRepository

if TYPE_CHECKING:
    from fireside_authoring.service.bodies import WorldBodyService


def entity_fingerprint(entity: Entity) -> str:
    return hashlib.sha256(json.dumps(entity.model_dump(), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _meta_for(doc_type: str, meta: DocumentMeta | None, *, requested: bool) -> DocumentMeta | None:
    """Typed metadata belongs to the system-special document types only.

    A document that stops being a special type loses its metadata; metadata asked for on a plain type is rejected.
    """
    model = SPECIAL_DOC_TYPES.get(doc_type)
    if model is None:
        if requested and meta is not None:
            raise ValidationError("This document type has no metadata", {"doc_type": doc_type})
        return None
    if meta is None:
        return TableUiMeta() if doc_type == "table_ui" else None
    if type(meta) is not model:
        raise ValidationError("Metadata does not belong to this document type", {"doc_type": doc_type})
    return meta


class EntityService(BaseService):
    worlds: WorldRepository
    entities: EntityRepository
    modules: ModuleRepository
    media_assets: MediaAssetRepository
    rule_snapshots: RuleRepository
    bodies: WorldBodyService
    references: WorldReferenceService

    async def document_schema(self, world_id: WorldId) -> RuleDocumentSchema:
        world = await self.worlds.get(world_id)
        if world is None:
            raise NotFound("world", world_id)
        if world.kind == "rule":
            return base_world_schema()
        module = await self.modules.by_world(world_id) if world.kind == "module" else None
        return await self.rule_snapshots.document_schema(module.rules if module else world.rules)

    async def get_entity(self, entity_id: EntityId) -> Entity:
        entity = await self.entities.get(entity_id)
        if entity is None:
            raise NotFound("document", entity_id)
        return entity

    async def list_entities(
        self, world_id: WorldId, *, doc_type: str | None = None, q: str | None = None
    ) -> list[Entity]:
        query = normalize_name(q or "")
        return [
            e
            for e in await self.entities.list(world_id)
            if (not doc_type or e.doc_type == doc_type)
            and any(query in normalize_name(name) for name in (e.name, *e.aliases))
        ]

    async def _validate(
        self, entity: Entity, *, tree: tuple[TreeNode, ...] = (), parent_id: str | None = None
    ) -> DocumentTypeSchema:
        validate_names(entity, await self.entities.list(entity.container_id), tree=tree, parent_id=parent_id)
        definition = (await self.document_schema(entity.container_id)).doc_type(entity.doc_type)
        if definition is None and entity.source:
            original = await self.worlds.source_document(entity.source.snapshot_id, entity.source.document_id)
            if original and original.doc_type == entity.doc_type:
                return DocumentTypeSchema(key=entity.doc_type, label=entity.doc_type)
        if definition is None:
            raise ValidationError("Unknown document type", {"doc_type": entity.doc_type})
        return definition

    async def create_entity(
        self,
        world_id: WorldId,
        *,
        name: str,
        doc_type: str = "text",
        aliases: tuple[str, ...] | list[str] = (),
        summary: str = "",
        attributes: dict[str, JsonValue] | None = None,
        avatar_ref: str | None = None,
        meta: DocumentMeta | None = None,
        body_markdown: str | None = None,
        parent_id: str | None = None,
        resolve_links: bool = True,
    ) -> Entity:
        world = await self.worlds.get(world_id)
        if world is None:
            raise NotFound("world", world_id)
        if parent_id is not None and not any(n.kind == "folder" and n.id == parent_id for n in world.file_tree):
            raise ValidationError("Unknown parent folder", {"parent_id": parent_id})

        entity = Entity(
            id=new_entity_id(),
            container_id=world_id,
            name=name.strip(),
            doc_type=doc_type,
            aliases=tuple(a.strip() for a in aliases),
            summary=summary,
            attributes=dict(attributes or {}),
            avatar_ref=avatar_ref,
            meta=_meta_for(doc_type, meta, requested=meta is not None),
        )
        definition = await self._validate(entity, tree=world.file_tree, parent_id=parent_id)
        defaults = {prop.key: prop.default_value() for prop in definition.properties if prop.default.strip()}
        entity = entity.model_copy(update={"attributes": defaults | entity.attributes})
        if body_markdown is None:
            body_markdown = definition.body_template

        if entity.doc_type == "table_ui":
            await self.validate_card(entity.model_copy(update={"body_markdown": body_markdown}))
        await self.entities.add(entity)
        updated_tree = (*world.file_tree, TreeNode(id=entity.id, kind="file", parent_id=parent_id))
        await self.worlds.save(world.model_copy(update={"file_tree": updated_tree}))
        edit = await self.bodies.replace(entity, body_markdown, resolve_links=resolve_links, bind_links=True)
        if resolve_links:
            await self.references.resolve(world_id, attribute_targets(entity.attributes))
        await self.rule_snapshots.refresh(world_id)
        return entity.model_copy(update={"body_markdown": edit.markdown})

    async def validate_card(self, entity: Entity) -> None:
        others = await self.entities.list(entity.container_id)
        validate_cards([entity, *(e for e in others if e.id != entity.id)])
        if isinstance(entity.meta, TableUiMeta):
            await self.media_assets.require_card_images(entity.meta)

    async def restore_source(self, entity_id: EntityId) -> Entity:
        entity = await self.get_entity(entity_id)
        source = entity.source
        if not source:
            raise ValidationError("Document has no world source")
        original = await self.worlds.source_document(source.snapshot_id, source.document_id)
        if original is None:
            raise NotFound("world document", source.document_id)
        world = await self.worlds.get(entity.container_id)
        restored = original.model_copy(
            update={
                "id": entity.id,
                "container_id": entity.container_id,
                "name": entity.name,
                "aliases": entity.aliases,
                "source": source.model_copy(update={"overridden": False}),
                # The reference keeps the typed metadata of its own container, such as its seat in this module.
                "meta": _meta_for(original.doc_type, entity.meta, requested=False),
            }
        )
        await self._validate(restored, tree=world.file_tree if world else ())
        await self.bodies.replace(entity, original.body_markdown, resolve_links=False)
        await self.entities.save(restored)
        return restored

    async def _validate_title_page_edit(self, entity: Entity, doc_type: str | None, avatar_ref: str | None) -> None:
        module = await self.modules.by_world(entity.container_id)
        if not module or module.front_page_id != entity.id:
            return
        if doc_type and doc_type != "text":
            raise ValidationError("The module title page must be a text document")
        if avatar_ref is not None:
            await self.media_assets.require_image(MediaAssetId(avatar_ref), field="avatar_ref")

    async def update_entity(
        self,
        entity_id: EntityId,
        *,
        name: str | None = None,
        doc_type: str | None = None,
        aliases: tuple[str, ...] | list[str] | None = None,
        summary: str | None = None,
        attributes: dict[str, JsonValue] | None = None,
        avatar_ref: str | None = None,
        clear_avatar: bool = False,
        meta: DocumentMeta | None = None,
        clear_meta: bool = False,
        expected_fingerprint: str | None = None,
        body_markdown: str | None = None,
        resolve_links: bool = True,
        rename_affected: set[EntityId] | None = None,
    ) -> Entity:
        entity = await self.get_entity(entity_id)
        if expected_fingerprint and entity_fingerprint(entity) != expected_fingerprint:
            raise PreconditionFailed(ErrorCode.E_AUTHORING_CONFLICT, "Document changed since review")
        if (doc_type and doc_type != entity.doc_type) or avatar_ref is not None:
            await self._validate_title_page_edit(entity, doc_type, None if clear_avatar else avatar_ref)
        world = await self.worlds.get(entity.container_id)
        tree = world.file_tree if world else ()
        before_entities = await self.entities.list(entity.container_id)
        updated = entity.model_copy(
            update={
                "name": name.strip() if name is not None else entity.name,
                "doc_type": doc_type or entity.doc_type,
                "aliases": tuple(aliases) if aliases is not None else entity.aliases,
                "summary": summary if summary is not None else entity.summary,
                "attributes": attributes if attributes is not None else entity.attributes,
                "avatar_ref": None if clear_avatar else avatar_ref if avatar_ref is not None else entity.avatar_ref,
                "meta": _meta_for(
                    doc_type or entity.doc_type,
                    None if clear_meta else meta if meta is not None else entity.meta,
                    requested=clear_meta or meta is not None,
                ),
            }
        )
        if entity.source and updated != entity and updated.model_copy(update={"meta": entity.meta}) != entity:
            # Typed metadata is container-local: seating a reference must not turn it into a module override.
            updated = updated.model_copy(update={"source": entity.source.model_copy(update={"overridden": True})})
        await self._validate(updated, tree=tree)
        if updated.doc_type == "table_ui":
            await self.validate_card(
                updated if body_markdown is None else updated.model_copy(update={"body_markdown": body_markdown})
            )
        await self.entities.save(updated)
        if body_markdown is not None:
            await self.bodies.replace(updated, body_markdown, resolve_links=resolve_links, bind_links=True)
        if resolve_links and attributes is not None:
            await self.references.resolve(
                entity.container_id, set(attribute_targets(attributes)) - set(attribute_targets(entity.attributes))
            )
        if updated.name != entity.name:
            propagated = await self._propagate_rename(entity, updated, before_entities, tree)
            if rename_affected is not None:
                rename_affected.update(propagated)
        await self.rule_snapshots.refresh(entity.container_id)
        return await self.get_entity(entity.id)

    async def _propagate_rename(
        self,
        previous: Entity,
        updated: Entity,
        before_entities: Sequence[Entity],
        tree: tuple[TreeNode, ...],
    ) -> set[EntityId]:
        after_entities = await self.entities.list(previous.container_id)
        catalog = build_link_catalog(after_entities, tree)
        folders = document_paths(tree)
        prev_folder = folders.get(previous.id, ())
        previous_path = "/".join((*prev_folder, previous.name))
        unique_previous = (
            sum(1 for e in before_entities if normalize_name(e.name) == normalize_name(previous.name)) == 1
        )
        new_target = catalog.canonical_target(updated.id) or updated.name
        impacted_names = {normalize_name(previous.name), normalize_name(updated.name)}
        impacted_ids = {e.id for e in after_entities if e.id == updated.id or normalize_name(e.name) in impacted_names}
        affected: set[EntityId] = set()

        for other in after_entities:
            if unique_previous:
                renamed_attrs = {
                    k: rename_attribute_links(v, previous.name, new_target) for k, v in other.attributes.items()
                }
                if renamed_attrs != other.attributes:
                    source = other.source.model_copy(update={"overridden": True}) if other.source else None
                    await self.entities.save(other.model_copy(update={"attributes": renamed_attrs, "source": source}))
                    affected.add(other.id)
            if other.source and not other.source.overridden:
                continue
            other_folder = folders.get(other.id, ())
            body_mutated = False

            def _rewrite_links(doc_tree: DocumentNode, f: tuple[str, ...] = other_folder) -> DocumentNode:
                nonlocal body_mutated
                next_tree = bind_document_links(
                    rename_document_links(
                        doc_tree,
                        previous.name,
                        updated.name,
                        entity_id=updated.id,
                        new_target=new_target,
                        previous_path=previous_path,
                        unique_previous=unique_previous,
                    ),
                    catalog,
                    current_folder=f,
                    only_entity_ids=impacted_ids,
                )
                if next_tree != doc_tree:
                    body_mutated = True
                return next_tree

            await self.bodies.transform(other.id, _rewrite_links, catalog=catalog)
            if body_mutated:
                affected.add(other.id)
        return affected

    async def delete_entity(self, entity_id: EntityId) -> None:
        entity = await self.get_entity(entity_id)
        module = await self.modules.by_world(entity.container_id)
        if module and module.front_page_id == entity_id:
            raise ValidationError("The module title page belongs to its module and cannot be deleted")
        world = await self.worlds.get(entity.container_id)
        if world is None:
            raise NotFound("world", entity.container_id)
        await self.worlds.save(
            world.model_copy(update={"file_tree": tuple(n for n in world.file_tree if n.id != entity_id)})
        )
        await self.entities.delete(entity_id)
        await self.rule_snapshots.refresh(entity.container_id)
