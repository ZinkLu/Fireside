"""Portable module archives."""

from __future__ import annotations

import asyncio
import io
import logging
import zipfile
from dataclasses import dataclass, replace
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.errors import ValidationError
from fireside_kernel.front_matter import split_front_matter
from pydantic import TypeAdapter

from fireside.module.avatars import AvatarFiles
from fireside.store.repos.rules import SqlRuleRepository
from fireside.store.repos.world import SqlWorldRepository
from fireside.world.markdown.entry import file_text
from fireside.world.markdown.module import (
    MODULE_FILE,
    ModuleSources,
    module_files,
    module_sources,
    parse_module_sources,
)
from fireside.world.service.worlds import validate_tree
from fireside_models.ids import EntityId, ModuleVersionId, RuleSnapshotId, stable_id
from fireside_models.limits import MODULE_PACKAGE_BYTES
from fireside_models.media import AvatarFile
from fireside_models.module import ModuleContent, ModuleVersion
from fireside_models.rule import RuleDocumentSchema, RuleSnapshot, resolve_rule_schema, rule_fingerprint
from fireside_models.world import Entity, Origin, WorldSnapshot, document_paths

if TYPE_CHECKING:
    from fireside.module.service.modules import ModuleService
    from fireside.rule.service.rules import RuleService

logger = logging.getLogger(__name__)

MAX_PACKAGE_BYTES = MODULE_PACKAGE_BYTES
#: Limit individual entries and total decompressed bytes.
_MAX_ENTRY_BYTES = 64 * 1024 * 1024
_MAX_TOTAL_BYTES = 256 * 1024 * 1024
_WORLDS = TypeAdapter(tuple[WorldSnapshot, ...])
_RULE = TypeAdapter(RuleSnapshot)
_WORLD_FILE = ".fireside/worlds.json"
_RULE_FILE = ".fireside/rule.json"
_NOT_A_PACKAGE = "Expected a Fireside module archive or a Markdown folder containing module.md"


@dataclass(frozen=True, kw_only=True)
class ParsedPackage:
    content: ModuleContent
    files: dict[str, AvatarFile]
    schema: RuleDocumentSchema | None = None
    worlds: tuple[WorldSnapshot, ...] = ()
    rule: RuleSnapshot | None = None


def _safe_name(title: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in title).strip("-") or "module"


def package_filename(content: ModuleContent) -> str:
    return f"{_safe_name(content.title)}.fireside.zip"


def _pack(
    content: ModuleContent,
    files: dict[str, AvatarFile],
    worlds: tuple[WorldSnapshot, ...] = (),
    rule: RuleSnapshot | None = None,
) -> bytes:
    refs = {ref: "assets/" + ref for ref in files}
    export = content.model_copy(
        update={
            "entities": tuple(
                doc.model_copy(update={"avatar_ref": refs.get(doc.avatar_ref)}) if doc.avatar_ref else doc
                for doc in content.entities
            )
        }
    )
    entries = module_files(export)
    manifest = dict(entries)[MODULE_FILE]
    meta, body = split_front_matter(MODULE_FILE, manifest)
    if files:
        meta["assets"] = {
            refs[ref]: {"name": PurePosixPath(file.name).name, "mime": file.mime} for ref, file in files.items()
        }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        if worlds:
            archive.writestr(_WORLD_FILE, _WORLDS.dump_json(worlds))
        if rule:
            archive.writestr(_RULE_FILE, _RULE.dump_json(rule))
        archive.writestr(MODULE_FILE, file_text(meta, body))
        for name, source in entries[1:]:
            archive.writestr(name, source)
        for parts in document_paths(content.file_tree, kind="folder").values():
            archive.writestr("/".join(parts) + "/", b"")
        for ref, file in files.items():
            archive.writestr(refs[ref], file.data)
    return buffer.getvalue()


def _archive_entries(archive: zipfile.ZipFile) -> tuple[PurePosixPath, list[PurePosixPath], list[zipfile.ZipInfo]]:
    entries = archive.infolist()
    names = [PurePosixPath(info.filename) for info in entries]
    if any(path.is_absolute() or ".." in path.parts for path in names) or len(set(names)) != len(names):
        raise ValidationError("Archive entries must have unique relative paths")
    if sum(info.file_size for info in entries) > _MAX_TOTAL_BYTES or any(
        info.file_size > _MAX_ENTRY_BYTES for info in entries
    ):
        raise ValidationError("Uncompressed archive exceeds its size limit")
    manifests = [path for path in names if path.name == MODULE_FILE and len(path.parts) <= 2]
    if len(manifests) != 1:
        raise ValidationError(_NOT_A_PACKAGE)
    return manifests[0].parent, names, entries


def _unpack(data: bytes) -> tuple[ModuleSources, dict[str, AvatarFile], tuple[WorldSnapshot, ...], RuleSnapshot | None]:
    if len(data) > MAX_PACKAGE_BYTES:
        raise ValidationError("Module archive exceeds 64 MiB")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            root, names, entries = _archive_entries(archive)
            files = []
            directories = []
            for path, info in zip(names, entries, strict=True):
                if not path.is_relative_to(root):
                    continue
                relative = path.relative_to(root)
                if not relative.parts or any(part.startswith(".") or part == "__MACOSX" for part in relative.parts):
                    continue
                if info.is_dir():
                    directories.append(relative.as_posix())
                elif relative.suffix.lower() == ".md":
                    files.append((relative.as_posix(), archive.read(info).decode("utf-8-sig")))
            sources = module_sources(files, default_title=root.name)
            assets = {}
            for name, metadata in sources.front.get("assets", {}).items():
                path = PurePosixPath(name)
                if path.is_absolute() or ".." in path.parts:
                    raise ValidationError("Invalid avatar file path")
                assets[name] = AvatarFile(
                    data=archive.read(str(root / path)), name=str(metadata["name"]), mime=str(metadata["mime"])
                )
            worlds = _WORLDS.validate_json(archive.read(str(root / _WORLD_FILE))) if root / _WORLD_FILE in names else ()
            rule = _RULE.validate_json(archive.read(str(root / _RULE_FILE))) if root / _RULE_FILE in names else None
            return replace(sources, directories=tuple(d for d in directories if d != "assets")), assets, worlds, rule
    except (zipfile.BadZipFile, KeyError, ValueError, TypeError, AttributeError) as exc:
        raise ValidationError("Invalid module archive") from exc


def _validate_rule(source: ModuleSources, rule: RuleSnapshot) -> None:
    validate_tree(rule.file_tree, {d.id for d in rule.documents})
    paths = document_paths(rule.file_tree)
    if len(paths) != len(rule.documents) or any(
        d.source or d.path != "/".join((*paths[d.id], d.name)) for d in rule.documents
    ):
        raise ValidationError("Invalid rule document paths")
    actual = rule_fingerprint(rule.system, rule.title, rule.doc_types, rule.file_tree, rule.documents)
    if (
        rule.system != source.rules
        or rule.id != source.front.get("rule_snapshot_id")
        or rule.fingerprint != actual
        or rule.id != stable_id("rsn", actual)
    ):
        raise ValidationError("Invalid bundled rule snapshot")


def _world_dependencies(
    content: ModuleContent, worlds: tuple[WorldSnapshot, ...], schema: RuleDocumentSchema
) -> set[str]:
    if tuple(world.binding for world in worlds) != content.sources:
        raise ValidationError("World editions must match the module bindings")
    originals: dict[tuple[str, EntityId], Entity] = {}
    avatars: set[str] = set()
    for world in worlds:
        key = world.binding.snapshot_id
        ids: set[str] = {d.id for d in world.documents}
        validate_tree(world.edition.file_tree, ids)
        if len(ids) != len(world.documents) or any(
            d.source or d.container_id != world.edition.world_id for d in world.documents
        ):
            raise ValidationError("Invalid world edition documents")
        originals.update({(key, d.id): d for d in world.documents})
        avatars.update("assets/" + d.avatar_ref for d in world.documents if d.avatar_ref)
    for doc in content.entities:
        if doc.source:
            original = originals.get((doc.source.snapshot_id, doc.source.document_id))
            if original is None:
                raise ValidationError("Unknown world document reference")
            if doc.doc_type != original.doc_type and (not doc.source.overridden or not schema.doc_type(doc.doc_type)):
                raise ValidationError("Invalid document type for world reference")
    return avatars


class ModulePackageService(BaseService):
    module_service: ModuleService
    avatars: AvatarFiles
    worlds: SqlWorldRepository
    rule_service: RuleService
    rule_snapshots: SqlRuleRepository

    async def export(self, version_id: ModuleVersionId) -> tuple[str, bytes]:
        version = await self.module_service.version(version_id)
        files: dict[str, AvatarFile] = {}
        worlds = []
        for source in version.content.sources:
            world = await self.worlds.snapshot(source.snapshot_id)
            if world is None:
                raise ValidationError("Missing pinned world edition")
            worlds.append(world)
        rule = (
            await self.rule_snapshots.get(version.content.rule_snapshot_id)
            if version.content.rule_snapshot_id
            else None
        )
        for entity in (
            *version.content.entities,
            *(e for w in worlds for e in w.documents),
            *(rule.documents if rule else ()),
        ):
            ref = entity.avatar_ref
            if ref and ref not in files:
                file = await self.avatars.read(ref)
                if file is None:
                    raise ValidationError("A referenced avatar is unavailable", {"avatar_ref": ref})
                files[ref] = file
        data = await asyncio.to_thread(_pack, version.content, files, tuple(worlds), rule)
        logger.info("module package exported version=%s bytes=%d", version_id, len(data))
        return package_filename(version.content), data

    async def prepare_import(self, data: bytes) -> ParsedPackage:
        source, files, worlds, rule = await asyncio.to_thread(_unpack, data)
        if rule:
            _validate_rule(source, rule)
        if pin := source.front.get("rule_snapshot_id"):
            snapshot = rule or await self.rule_snapshots.get(RuleSnapshotId(str(pin)))
            if snapshot is None or snapshot.system != source.rules:
                raise ValidationError("Install the rule snapshot required by this module version")
            schema = resolve_rule_schema(source.rules, title=snapshot.title, extra_doc_types=snapshot.doc_types)
        else:
            schema = await self.rule_snapshots.document_schema(source.rules)
        folder = await asyncio.to_thread(parse_module_sources, source, schema)
        refs = {doc.avatar_ref for doc in folder.content.entities if doc.avatar_ref is not None}
        refs.update(_world_dependencies(folder.content, worlds, schema))
        if rule:
            refs.update("assets/" + d.avatar_ref for d in rule.documents if d.avatar_ref)
        if refs != set(files):
            raise ValidationError("Avatar files must match the references in the module")
        return ParsedPackage(
            content=folder.content, files=files, schema=schema if not pin else None, worlds=worlds, rule=rule
        )

    async def install(self, package: ParsedPackage) -> ModuleVersion:
        if package.schema is not None and package.schema != await self.rule_snapshots.document_schema(
            package.content.rules
        ):
            raise ValidationError("The rule schema changed during import")
        refs = {ref: await self.avatars.save(file) for ref, file in package.files.items()}
        rule_id = package.content.rule_snapshot_id
        if rule := package.rule:
            docs = tuple(
                d.model_copy(update={"avatar_ref": refs["assets/" + d.avatar_ref]}) if d.avatar_ref else d
                for d in rule.documents
            )
            fingerprint = rule_fingerprint(rule.system, rule.title, rule.doc_types, rule.file_tree, docs)
            rule_id = RuleSnapshotId(stable_id("rsn", fingerprint))
            await self.rule_service.install_snapshot(
                rule.model_copy(update={"documents": docs, "fingerprint": fingerprint, "id": rule_id})
            )
        pins = {}
        bindings = []
        for world, previous in zip(package.worlds, package.content.sources, strict=True):
            documents = tuple(
                e.model_copy(update={"avatar_ref": refs["assets/" + e.avatar_ref]}) if e.avatar_ref else e
                for e in world.documents
            )
            imported = world.model_copy(update={"documents": documents})
            await self.worlds.save_snapshot(imported)
            binding = imported.binding
            bindings.append(binding)
            pins[previous.snapshot_id] = binding.snapshot_id

        def local(entity: Entity) -> Entity:
            source = (
                entity.source.model_copy(update={"snapshot_id": pins[entity.source.snapshot_id]})
                if entity.source
                else None
            )
            return entity.model_copy(
                update={"avatar_ref": refs[entity.avatar_ref] if entity.avatar_ref else None, "source": source}
            )

        content = package.content.model_copy(
            update={
                "rule_snapshot_id": rule_id,
                "sources": tuple(bindings),
                "entities": tuple(local(e) for e in package.content.entities),
            }
        )
        return await self.module_service.install(content, origin=Origin(kind="imported"))


__all__ = ["MAX_PACKAGE_BYTES", "ModulePackageService", "ParsedPackage", "package_filename"]
