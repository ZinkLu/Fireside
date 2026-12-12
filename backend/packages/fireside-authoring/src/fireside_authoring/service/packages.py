"""Portable module archives."""

from __future__ import annotations

import asyncio
import io
import logging
import zipfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, cast

from fireside_docs.body_images import (
    ARCHIVE_PREFIX,
    ASSET_PREFIX,
    extract_body_archive_paths,
    extract_body_asset_ids,
    rewrite_body_asset_refs,
)
from fireside_ioc import BaseService
from fireside_kernel.errors import ValidationError
from fireside_kernel.front_matter import split_front_matter
from pydantic import JsonValue, TypeAdapter
from pydantic import ValidationError as PydanticValidationError

from fireside_authoring.avatars import AvatarFiles
from fireside_authoring.markdown.entry import file_text
from fireside_authoring.markdown.module import (
    MODULE_FILE,
    ModuleSources,
    module_files,
    module_sources,
    parse_module_sources,
)
from fireside_authoring.service.worlds import validate_tree
from fireside_authoring.table_ui import validate_cards
from fireside_models.ids import EntityId, MediaAssetId, ModuleVersionId, RuleSnapshotId, stable_id
from fireside_models.limits import MODULE_PACKAGE_BYTES
from fireside_models.media import MEDIA_ROLES, AvatarFile, FaceFocus, MediaRole, StageFrame
from fireside_models.module import ModuleContent, ModuleVersion
from fireside_models.rule import RuleDocumentSchema, RuleSnapshot, resolve_rule_schema, rule_fingerprint
from fireside_models.world import DocumentMeta, Entity, Origin, WorldSnapshot, document_paths
from fireside_store.repos.rules import RuleRepository
from fireside_store.repos.world import WorldRepository

if TYPE_CHECKING:
    from fireside_authoring.service.modules import ModuleService
    from fireside_authoring.service.rules import RuleService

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
_ASSET_DIR = "assets/"
#: Media asset IDs carry the `med` prefix registered in `fireside_models.ids`.
_ASSET_PREFIX = "med_"


def _collect(value: JsonValue, keep: Callable[[str], bool]) -> set[str]:
    """Every string a JSON value holds anywhere in its nesting."""
    found: set[str] = set()
    if isinstance(value, str):
        if keep(value):
            found.add(value)
    elif isinstance(value, list):
        for item in value:
            found |= _collect(item, keep)
    elif isinstance(value, dict):
        for item in value.values():
            found |= _collect(item, keep)
    return found


def _asset_ids(value: JsonValue) -> set[str]:
    """Media asset IDs a JSON value names."""
    return _collect(value, lambda text: text.startswith(_ASSET_PREFIX))


def _archive_paths(value: JsonValue) -> set[str]:
    """Archive paths of the assets a JSON value names."""
    return _collect(value, lambda text: text.startswith(_ASSET_DIR))


def _map_assets(value: JsonValue, mapping: Mapping[str, str]) -> JsonValue:
    """Replace every asset reference a JSON value holds."""
    if isinstance(value, str):
        return mapping.get(value, value)
    if isinstance(value, list):
        return [_map_assets(item, mapping) for item in value]
    if isinstance(value, dict):
        return {key: _map_assets(item, mapping) for key, item in value.items()}
    return value


def _meta_assets(meta: DocumentMeta | None, mapping: Mapping[str, str]) -> DocumentMeta | None:
    """Rewrite the assets a document's typed metadata names."""
    if meta is None:
        return None
    return type(meta).model_validate(_map_assets(meta.model_dump(), mapping))


def _entity_assets(entity: Entity) -> set[str]:
    """Media asset IDs a document names in its avatar, typed metadata, and standalone body images."""
    found = _asset_ids(entity.meta.model_dump()) if entity.meta else set()
    if entity.avatar_ref:
        found.add(entity.avatar_ref)
    found |= extract_body_asset_ids(entity.body_markdown)
    return found


def _packed(entity: Entity, refs: Mapping[str, str]) -> Entity:
    """Point a module document's avatar, typed metadata, and standalone body images at archive asset paths."""
    update: dict[str, object] = {}
    if entity.avatar_ref:
        update["avatar_ref"] = refs.get(entity.avatar_ref)
    if entity.meta:
        update["meta"] = _meta_assets(entity.meta, refs)
    if entity.body_markdown:
        rewritten = rewrite_body_asset_refs(entity.body_markdown, refs, from_prefix=ASSET_PREFIX, to_prefix="")
        if rewritten != entity.body_markdown:
            update["body_markdown"] = rewritten
    return entity.model_copy(update=update) if update else entity


def _with_assets[E: Entity](entity: E, mapping: Mapping[str, str]) -> E:
    """Point a document's avatar, typed metadata, and standalone body images at the installed assets."""
    update: dict[str, object] = {}
    if entity.avatar_ref:
        update["avatar_ref"] = mapping[entity.avatar_ref]
    if entity.meta:
        update["meta"] = _meta_assets(entity.meta, mapping)
    if entity.body_markdown:
        rewritten = rewrite_body_asset_refs(
            entity.body_markdown,
            mapping,
            from_prefix=ARCHIVE_PREFIX,
            to_prefix=ASSET_PREFIX,
            match_with_prefix=True,
        )
        rewritten = rewrite_body_asset_refs(rewritten, mapping, from_prefix=ASSET_PREFIX, to_prefix=ASSET_PREFIX)
        if rewritten != entity.body_markdown:
            update["body_markdown"] = rewritten
    return entity.model_copy(update=update) if update else entity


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


def _asset_manifest_entry(file: AvatarFile) -> dict[str, object]:
    entry: dict[str, object] = {"name": PurePosixPath(file.name).name, "mime": file.mime}
    if file.role is not None:
        entry["role"] = file.role
    if file.focus is not None:
        entry["focus"] = file.focus.model_dump()
    if file.stage_frame is not None:
        entry["stage_frame"] = file.stage_frame.model_dump()
    if file.license_note is not None:
        entry["license_note"] = file.license_note
    return entry


def _parse_asset_path(raw_path: object) -> str:
    if not isinstance(raw_path, str):
        raise ValidationError("Invalid asset manifest entry")
    path = PurePosixPath(raw_path)
    if (
        path.is_absolute()
        or ".." in path.parts
        or len(path.parts) < 2
        or path.parts[0] != "assets"
        or path.as_posix() != raw_path
    ):
        raise ValidationError("Invalid avatar file path")
    return raw_path


def _parse_asset_entry(raw_path: str, metadata: object, raw_files: Mapping[str, bytes]) -> AvatarFile:
    if not isinstance(metadata, Mapping):
        raise ValidationError("Invalid asset manifest entry")
    if raw_path not in raw_files:
        raise ValidationError("Missing media asset file", {"path": raw_path})
    if "name" not in metadata or "mime" not in metadata:
        raise ValidationError("Invalid asset metadata", {"path": raw_path})
    role: MediaRole | None = None
    if (role_raw := metadata.get("role")) is not None:
        role_str = str(role_raw)
        if role_str not in MEDIA_ROLES:
            raise ValidationError("Invalid asset role", {"path": raw_path, "role": role_str})
        role = cast("MediaRole", role_str)
    focus: FaceFocus | None = None
    if (focus_raw := metadata.get("focus")) is not None:
        try:
            focus = FaceFocus.model_validate(focus_raw)
        except PydanticValidationError as exc:
            raise ValidationError("Invalid asset face focus", {"path": raw_path}) from exc
    stage_frame = None
    if (frame_raw := metadata.get("stage_frame")) is not None:
        try:
            stage_frame = StageFrame.model_validate(frame_raw)
        except PydanticValidationError as exc:
            raise ValidationError("Invalid asset stage frame", {"path": raw_path}) from exc
    license_raw = metadata.get("license_note")
    return AvatarFile(
        data=raw_files[raw_path],
        name=str(metadata["name"]),
        mime=str(metadata["mime"]),
        role=role,
        focus=focus,
        stage_frame=stage_frame,
        license_note=str(license_raw) if license_raw is not None else None,
    )


def parse_asset_manifest(front: Mapping[str, object], raw_files: Mapping[str, bytes]) -> dict[str, AvatarFile]:
    """Validate and decode the `assets` front-matter manifest against the bundled asset bytes."""
    declared = front.get("assets")
    if declared is None:
        if raw_files:
            raise ValidationError("Media files must match the references in the module")
        return {}
    if not isinstance(declared, Mapping):
        raise ValidationError("Invalid asset manifest")
    assets = {
        (path := _parse_asset_path(raw_path)): _parse_asset_entry(path, metadata, raw_files)
        for raw_path, metadata in declared.items()
    }
    if set(raw_files) != set(assets):
        raise ValidationError("Media files must match the references in the module")
    return assets


def module_archive_refs(content: ModuleContent) -> set[str]:
    """Archive asset paths referenced by a module's cover, avatars, typed metadata, and standalone body images."""
    refs = {doc.avatar_ref for doc in content.entities if doc.avatar_ref is not None}
    if content.cover_ref is not None:
        refs.add(content.cover_ref)
    for doc in content.entities:
        if doc.meta:
            refs |= _archive_paths(doc.meta.model_dump())
        if extract_body_asset_ids(doc.body_markdown):
            raise ValidationError("Module body images must reference archive asset paths", {"document": doc.name})
        refs |= extract_body_archive_paths(doc.body_markdown)
    return refs


def validate_module_assets(
    content: ModuleContent, files: Mapping[str, AvatarFile], *, extra_refs: set[str] | None = None
) -> None:
    """Enforce exact equality between declared media files and every asset reference in the module."""
    validate_cards(content.entities, packed=True)
    refs = module_archive_refs(content)
    if extra_refs:
        refs |= extra_refs
    if refs != set(files):
        raise ValidationError("Media files must match the references in the module")


def bind_module_assets(content: ModuleContent, mapping: Mapping[str, str]) -> ModuleContent:
    """Point a module's cover and every document's avatar, metadata, and body images at installed asset IDs."""
    if not mapping:
        return content
    update: dict[str, object] = {"entities": tuple(_with_assets(doc, mapping) for doc in content.entities)}
    if content.cover_ref is not None:
        update["cover_ref"] = MediaAssetId(mapping[content.cover_ref])
    return content.model_copy(update=update)


def _pack(
    content: ModuleContent,
    files: dict[str, AvatarFile],
    worlds: tuple[WorldSnapshot, ...] = (),
    rule: RuleSnapshot | None = None,
) -> bytes:
    refs = {ref: _ASSET_DIR + ref for ref in files}
    # Embedded snapshots are content-addressed. Re-pin both the manifest and references
    # whenever portable layout paths change the bytes used for their fingerprints.
    packed_worlds = tuple(
        world.model_copy(
            update={
                "documents": tuple(_packed(doc, refs) if doc.doc_type == "table_ui" else doc for doc in world.documents)
            }
        )
        for world in worlds
    )
    pins = {old.binding.snapshot_id: new.binding.snapshot_id for old, new in zip(worlds, packed_worlds, strict=True)}
    worlds = packed_worlds
    if rule:
        docs = tuple(
            doc.model_copy(update={"meta": _meta_assets(doc.meta, refs)}) if doc.doc_type == "table_ui" else doc
            for doc in rule.documents
        )
        fingerprint = rule_fingerprint(rule.system, rule.title, rule.doc_types, rule.file_tree, docs)
        rule = rule.model_copy(
            update={"documents": docs, "fingerprint": fingerprint, "id": RuleSnapshotId(stable_id("rsn", fingerprint))}
        )

    def portable(doc: Entity) -> Entity:
        packed = _packed(doc, refs)
        if doc.source:
            return packed.model_copy(
                update={"source": doc.source.model_copy(update={"snapshot_id": pins[doc.source.snapshot_id]})}
            )
        return packed

    export = content.model_copy(
        update={
            "cover_ref": MediaAssetId(refs[content.cover_ref]) if content.cover_ref else None,
            "entities": tuple(portable(doc) for doc in content.entities),
            "rule_snapshot_id": rule.id if rule else content.rule_snapshot_id,
            "sources": tuple(world.binding for world in worlds) if worlds else content.sources,
        }
    )
    entries = module_files(export)
    manifest = dict(entries)[MODULE_FILE]
    meta, body = split_front_matter(MODULE_FILE, manifest)
    if files:
        meta["assets"] = {refs[ref]: _asset_manifest_entry(file) for ref, file in files.items()}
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
            raw_assets: dict[str, bytes] = {}
            for path, info in zip(names, entries, strict=True):
                if not path.is_relative_to(root):
                    continue
                relative = path.relative_to(root)
                if not relative.parts or any(part.startswith(".") or part == "__MACOSX" for part in relative.parts):
                    continue
                if info.is_dir():
                    directories.append(relative.as_posix())
                elif relative.parts[0] == "assets":
                    raw_assets[relative.as_posix()] = archive.read(info)
                elif relative.suffix.lower() == ".md":
                    files.append((relative.as_posix(), archive.read(info).decode("utf-8-sig")))
            sources = module_sources(files, default_title=root.name)
            assets = parse_asset_manifest(sources.front, raw_assets)
            worlds = _WORLDS.validate_json(archive.read(str(root / _WORLD_FILE))) if root / _WORLD_FILE in names else ()
            rule = _RULE.validate_json(archive.read(str(root / _RULE_FILE))) if root / _RULE_FILE in names else None
            return replace(sources, directories=tuple(d for d in directories if d != "assets")), assets, worlds, rule
    except ValidationError:
        raise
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
        validate_cards(world.documents, packed=True)
        for doc in world.documents:
            if doc.meta:
                avatars.update(_archive_paths(doc.meta.model_dump()))
        key = world.binding.snapshot_id
        ids: set[str] = {d.id for d in world.documents}
        validate_tree(world.edition.file_tree, ids)
        if len(ids) != len(world.documents) or any(
            d.source or d.container_id != world.edition.world_id for d in world.documents
        ):
            raise ValidationError("Invalid world edition documents")
        originals.update({(key, d.id): d for d in world.documents if d.doc_type != "table_ui"})
        avatars.update(_ASSET_DIR + d.avatar_ref for d in world.documents if d.avatar_ref)
        avatars.update(_ASSET_DIR + ref for d in world.documents if d.meta for ref in _asset_ids(d.meta.model_dump()))
        avatars.update(_ASSET_DIR + ref for d in world.documents for ref in extract_body_asset_ids(d.body_markdown))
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
    worlds: WorldRepository
    rule_service: RuleService
    rule_snapshots: RuleRepository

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
        asset_refs: list[str] = []
        if version.content.cover_ref:
            asset_refs.append(version.content.cover_ref)
        for entity in (
            *version.content.entities,
            *(e for w in worlds for e in w.documents),
            *(rule.documents if rule else ()),
        ):
            asset_refs.extend(_entity_assets(entity))
        for ref in asset_refs:
            if ref in files:
                continue
            file = await self.avatars.read(ref)
            if file is None:
                raise ValidationError("A referenced media asset is unavailable", {"asset_id": ref})
            card = version.content.front_page_card
            if card and ref == card.cover_ref:
                file = file.model_copy(update={"stage_frame": card.stage_frame})
            files[ref] = file
        data = await asyncio.to_thread(_pack, version.content, files, tuple(worlds), rule)
        logger.info("module package exported version=%s bytes=%d", version_id, len(data))
        return package_filename(version.content), data

    async def prepare_import(self, data: bytes) -> ParsedPackage:
        source, files, worlds, rule = await asyncio.to_thread(_unpack, data)
        if rule:
            _validate_rule(source, rule)
            validate_cards(rule.documents, packed=True)
        if pin := source.front.get("rule_snapshot_id"):
            snapshot = rule or await self.rule_snapshots.get(RuleSnapshotId(str(pin)))
            if snapshot is None or snapshot.system != source.rules:
                raise ValidationError("Install the rule snapshot required by this module version")
            schema = resolve_rule_schema(source.rules, title=snapshot.title, extra_doc_types=snapshot.doc_types)
        else:
            schema = await self.rule_snapshots.document_schema(source.rules)
        folder = await asyncio.to_thread(parse_module_sources, source, schema)
        extra_refs = _world_dependencies(folder.content, worlds, schema)
        if rule:
            for doc in rule.documents:
                if doc.meta:
                    extra_refs.update(_archive_paths(doc.meta.model_dump()))
            extra_refs.update(_ASSET_DIR + d.avatar_ref for d in rule.documents if d.avatar_ref)
            extra_refs.update(
                _ASSET_DIR + ref for d in rule.documents if d.meta for ref in _asset_ids(d.meta.model_dump())
            )
            extra_refs.update(
                _ASSET_DIR + ref for d in rule.documents for ref in extract_body_asset_ids(d.body_markdown)
            )
        validate_module_assets(folder.content, files, extra_refs=extra_refs)
        return ParsedPackage(
            content=folder.content, files=files, schema=schema if not pin else None, worlds=worlds, rule=rule
        )

    async def install(self, package: ParsedPackage) -> ModuleVersion:
        if package.schema is not None and package.schema != await self.rule_snapshots.document_schema(
            package.content.rules
        ):
            raise ValidationError("The rule schema changed during import")
        refs = {ref: await self.avatars.save(file, provenance="imported") for ref, file in package.files.items()}
        #: Asset IDs behind the archive paths, for the worlds and rules that keep raw IDs in their JSON.
        raw = {path.removeprefix(_ASSET_DIR): asset_id for path, asset_id in refs.items()} | refs

        rule_id = package.content.rule_snapshot_id
        if rule := package.rule:
            docs = tuple(_with_assets(d, raw) for d in rule.documents)
            fingerprint = rule_fingerprint(rule.system, rule.title, rule.doc_types, rule.file_tree, docs)
            rule_id = RuleSnapshotId(stable_id("rsn", fingerprint))
            await self.rule_service.install_snapshot(
                rule.model_copy(update={"documents": docs, "fingerprint": fingerprint, "id": rule_id})
            )
        pins = {}
        bindings = []
        for world, previous in zip(package.worlds, package.content.sources, strict=True):
            documents = tuple(_with_assets(e, raw) for e in world.documents)
            imported = world.model_copy(update={"documents": documents})
            await self.module_service.world_service.validate_layouts(documents)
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
            return _with_assets(entity, refs).model_copy(update={"source": source})

        content = package.content.model_copy(
            update={
                "rule_snapshot_id": rule_id,
                "sources": tuple(bindings),
                "cover_ref": MediaAssetId(refs[package.content.cover_ref]) if package.content.cover_ref else None,
                "entities": tuple(local(e) for e in package.content.entities),
            }
        )
        return await self.module_service.install(content, origin=Origin(kind="imported"))


__all__ = [
    "MAX_PACKAGE_BYTES",
    "ModulePackageService",
    "ParsedPackage",
    "bind_module_assets",
    "module_archive_refs",
    "package_filename",
    "parse_asset_manifest",
    "validate_module_assets",
]
