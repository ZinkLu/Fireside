"""Rule workspace editing and installation from a Markdown folder."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from fireside_docs.document import document_from_markdown, document_markdown
from fireside_ioc import BaseService
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.front_matter import split_front_matter
from pydantic import TypeAdapter
from pydantic import ValidationError as InputError

from fireside_authoring.copy import copy_world_content, remap_file_tree
from fireside_authoring.markdown.entry import EntryFile, parse_entry_file
from fireside_authoring.markdown.module import add_folder
from fireside_authoring.markdown.world import folder_documents
from fireside_models.ids import RuleSnapshotId, WorldId, new_entity_id, stable_id
from fireside_models.limits import RULE_PACKAGE_BYTES
from fireside_models.rule import DocumentTypeSchema, Rule, RuleDocument, RuleSnapshot, check_rule_id, rule_fingerprint
from fireside_models.world import Entity, TreeNode, document_paths
from fireside_store.repos.rules import RuleRepository
from fireside_store.repos.world import EntityRepository

if TYPE_CHECKING:
    from fireside_authoring.service.worlds import WorldService

_DOC_TYPES = TypeAdapter(tuple[DocumentTypeSchema, ...])


@dataclass(frozen=True)
class RuleFolder:
    system: str
    title: str
    doc_types: tuple[DocumentTypeSchema, ...]
    entries: tuple[EntryFile, ...]


def parse_rule_folder(files: Sequence[tuple[str, str]]) -> RuleFolder:
    paths = dict(files)
    if len(paths) != len(files) or "rule.md" not in paths:
        raise ValidationError("Expected a rule.md manifest and unique document paths")
    front, _ = split_front_matter("rule.md", paths.pop("rule.md"))
    try:
        system = check_rule_id(str(front["system"]))
        types = _DOC_TYPES.validate_python(front.get("doc_types", []))
    except (InputError, KeyError) as exc:
        raise ValidationError("Invalid rule manifest") from exc
    entries = tuple(
        entry.model_copy(update={"body": document_markdown(document_from_markdown(entry.body))})
        for entry in (parse_entry_file(path, body) for path, body in paths.items())
    )
    seen_paths: set[tuple[tuple[str, ...], str]] = set()
    for e in entries:
        surfaces = [name.casefold() for name in (e.name, *e.aliases)]
        key = (tuple(p.casefold() for p in PurePosixPath(e.filename).parts[:-1]), e.name.casefold())
        if len(set(surfaces)) != len(surfaces) or key in seen_paths:
            raise ValidationError("Duplicate rule document name in the same folder")
        seen_paths.add(key)
    return RuleFolder(system, str(front.get("title") or system), types, entries)


def bundled_rule_snapshot(folder: RuleFolder) -> RuleSnapshot:
    world_id = WorldId(stable_id("wld", f"samples/rules/{folder.system}"))
    docs, tree = folder_documents(folder.entries, world_id)
    paths = document_paths(tree)
    documents = tuple(
        RuleDocument.of(doc, path="/".join((*paths[doc.id], doc.name)))
        for doc in sorted(docs, key=lambda doc: doc.name)
    )
    fingerprint = rule_fingerprint(folder.system, folder.title, folder.doc_types, tree, documents)
    return RuleSnapshot(
        id=RuleSnapshotId(stable_id("rsn", fingerprint)),
        system=folder.system,
        title=folder.title,
        fingerprint=fingerprint,
        doc_types=folder.doc_types,
        file_tree=tree,
        documents=documents,
    )


def parse_rule_zip(raw: bytes) -> RuleFolder:
    if len(raw) > RULE_PACKAGE_BYTES:
        raise ValidationError("Rule archive exceeds 32 MiB")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entries = [i for i in z.infolist() if not i.is_dir() and i.filename.endswith(".md")]
            if sum(i.file_size for i in entries) > RULE_PACKAGE_BYTES or len(entries) > 2500:
                raise ValidationError("Rule archive too large")
            roots = [PurePosixPath(i.filename).parent for i in entries if PurePosixPath(i.filename).name == "rule.md"]
            if len(roots) != 1:
                raise ValidationError("Expected one rule.md manifest")
            files = []
            for i in entries:
                path = PurePosixPath(i.filename)
                if path.is_absolute() or ".." in path.parts or not path.is_relative_to(roots[0]):
                    raise ValidationError("Invalid rule document path")
                files.append((str(path.relative_to(roots[0])), z.read(i).decode("utf-8-sig")))
            return parse_rule_folder(files)
    except (zipfile.BadZipFile, UnicodeError) as exc:
        raise ValidationError("Invalid rule Markdown archive") from exc


class RuleService(BaseService):
    rule_snapshots: RuleRepository
    entities: EntityRepository
    world_service: WorldService

    async def get(self, system: str) -> Rule:
        rule = await self.rule_snapshots.rule(system)
        if rule is None:
            raise NotFound("rule", system)
        return rule

    async def _metadata(self, system: str, title: str, doc_types: tuple[DocumentTypeSchema, ...]) -> Rule:
        check_rule_id(system)
        if not title.strip():
            raise ValidationError("Rule title is required")
        keys = [dt.key for dt in doc_types]
        if "table_ui" in keys:
            raise ValidationError("table_ui is a reserved document type")
        if len(keys) != len(set(keys)) or "text" in keys or any(not k.strip() for k in keys):
            raise ValidationError("Rule document types must be unique and text is reserved")
        for definition in doc_types:
            properties = [p.key for p in definition.properties]
            if any(not key.strip() for key in properties) or len(properties) != len(set(properties)):
                raise ValidationError("Property names must be unique within a document type")
            for prop in definition.properties:
                if prop.default.strip():
                    prop.default_value()
        existing = await self.rule_snapshots.rule(system)
        if existing:
            rule = existing.model_copy(update={"title": title, "doc_types": doc_types})
        else:
            world = await self.world_service.create_world(name=title, kind="rule")
            rule = Rule(system=system, title=title, world_id=world.id, doc_types=doc_types)
        await self.rule_snapshots.save_rule(rule)
        return rule

    async def save(self, system: str, title: str, doc_types: tuple[DocumentTypeSchema, ...]) -> Rule:
        rule = await self._metadata(system, title, doc_types)
        await self.world_service.update_world(rule.world_id, name=title)
        return await self.get(system)

    async def install_snapshot(self, snapshot: RuleSnapshot) -> None:
        await self.world_service.validate_layouts(snapshot.documents)
        if await self.rule_snapshots.rule(snapshot.system) is None:
            rule = await self._metadata(snapshot.system, snapshot.title, snapshot.doc_types)
            copied = copy_world_content(snapshot.documents, rule.world_id)
            for document in copied.entities:
                await self.world_service.copy_document(document)
            await self.world_service.update_world(
                rule.world_id, file_tree=remap_file_tree(snapshot.file_tree, copied.mapping)
            )
        await self.rule_snapshots.archive(snapshot)

    async def install(self, folder: RuleFolder) -> Rule:
        rule = await self._metadata(folder.system, folder.title, folder.doc_types)
        docs, _ = folder_documents(folder.entries, rule.world_id)
        await self.world_service.validate_layouts(docs)
        existing = {e.name: e for e in await self.entities.list(rule.world_id)}
        tree: list[TreeNode] = []
        folders: dict[tuple[str, ...], str] = {}
        for entry in folder.entries:
            previous = existing.pop(entry.name, None)
            entity = Entity(
                id=previous.id if previous else new_entity_id(),
                container_id=rule.world_id,
                name=entry.name,
                doc_type=entry.doc_type,
                aliases=entry.aliases,
                summary=entry.summary,
                attributes=entry.attributes,
                avatar_ref=entry.avatar_ref,
                meta=entry.meta,
            )
            if previous:
                await self.entities.save(entity)
                await self.world_service.bodies.replace(entity, entry.body)
            else:
                await self.world_service.copy_document(entity.model_copy(update={"body_markdown": entry.body}))
            parent = add_folder(PurePosixPath(entry.filename).parts[:-1], tree, folders)
            tree.append(TreeNode(id=entity.id, kind="file", parent_id=parent))
        for entity in existing.values():
            await self.entities.delete(entity.id)
        await self.world_service.update_world(rule.world_id, file_tree=tuple(tree), name=folder.title)
        return await self.get(rule.system)
