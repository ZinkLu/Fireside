"""Install a bundled adventure, its rules and its public library atomically."""

from __future__ import annotations

import asyncio
import logging

from fireside_ioc import BaseService
from fireside_kernel.errors import ValidationError
from fireside_kernel.repositories import TransactionScope

from fireside_authoring.avatars import AvatarFiles
from fireside_authoring.content import legacy_front_page
from fireside_authoring.markdown.module import module_sources, parse_module_sources
from fireside_authoring.markdown.world import parse_world_folder
from fireside_authoring.service.modules import ModuleService
from fireside_authoring.service.packages import bind_module_assets, parse_asset_manifest, validate_module_assets
from fireside_authoring.service.rules import RuleService, bundled_rule_snapshot, parse_rule_folder
from fireside_authoring.service.worlds import WorldService
from fireside_models.ids import new_entity_id
from fireside_models.media import AvatarFile
from fireside_models.module import ModuleContent
from fireside_models.rule import resolve_rule_schema
from fireside_models.samples import SampleInstall
from fireside_models.world import Origin
from fireside_samples.play import PlaySampleSpec, load_play_sample, load_rule_folder, load_world_folder
from fireside_store.repos.rules import RuleRepository
from fireside_store.repos.samples import SampleInstallRepository

logger = logging.getLogger(__name__)

SAMPLE_VERSION = "19"
# Catalogs 13–19 change only Spring Pavilion. Sunken Belfry keeps its v12 publication.
_EDITION_OVERRIDES = {
    ("13", "sunken-belfry"): "12",
    ("14", "sunken-belfry"): "12",
    ("15", "sunken-belfry"): "12",
    ("16", "sunken-belfry"): "12",
    ("17", "sunken-belfry"): "12",
    ("18", "sunken-belfry"): "12",
    ("19", "sunken-belfry"): "12",
}
# Only replace an editable rule that still matches a distributed edition.
_PREVIOUS_DND_RULES = {
    "9f991b82dc00bad596d2f9e8674f2ac42a9e70803a8295fc7098bc9f633a402d",  # v2
    "fbde53febb6124f45abd1d5696c5f89f418b5b1b70409fb62c89129390ff5ec1",  # v3
    "3969dfc92bb1d0a2349f51c66dfd10fd06d6599bf9c43fbc5c25124927da5675",  # v4
}
#: Public-world editions distributed with earlier sample versions; unedited entries follow the new edition.
_PREVIOUS_DND_WORLDS = {
    "3": "b447e924b3581450cc683ee04bc46c89e7cdda2fc6f6257c9fd0e45a1a1b17f1",
    "4": "a823e1a07f0feceea8e54cbfcbda02f80a12a0c88969c2fa484bfad90fb379ac",
}
#: Bundled adventures whose installations from these earlier sample versions upgrade on service start.
_UPGRADABLE = ("sunken-belfry", "spring-pavilion")
_UPGRADE_FROM = frozenset(
    {"2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18"}
)


def _sample_version(name: str) -> str:
    return _EDITION_OVERRIDES.get((SAMPLE_VERSION, name), SAMPLE_VERSION)


class SampleService(BaseService):
    """Install bundled adventures and keep factory installations on the current sample version."""

    sample_installs: SampleInstallRepository
    rule_snapshots: RuleRepository
    rule_service: RuleService
    world_service: WorldService
    module_service: ModuleService
    avatars: AvatarFiles
    transaction: TransactionScope

    async def current(self, name: str) -> SampleInstall | None:
        """Return the installation of the current sample version, or None when absent or outdated."""
        installed = await self.sample_installs.find(name)
        return installed if installed and installed.version == _sample_version(name) else None

    async def _prepare_content(
        self, content: ModuleContent, asset_files: dict[str, AvatarFile], spec: PlaySampleSpec
    ) -> ModuleContent:
        if content.front_page_id is None and content.entities and spec.description:
            # This catalog blurb was public before installation, separately from the old lobby introduction.
            content = legacy_front_page(
                content, content.entities[0].container_id, new_entity_id(), catalog_description=spec.description
            )
        if not asset_files:
            return content
        refs = {
            path: await self.avatars.save(
                file.model_copy(update={"license_note": file.license_note or spec.license_note or None}),
                provenance="sample",
            )
            for path, file in asset_files.items()
        }
        return bind_module_assets(content, refs)

    async def install(self, name: str) -> SampleInstall:
        """Install or upgrade a bundled adventure with its rules and public library in one transaction."""
        edition = _sample_version(name)
        existing = await self.sample_installs.find(name)
        if existing and existing.version == edition:
            return existing
        sample = await asyncio.to_thread(load_play_sample, name)
        raw = await asyncio.to_thread(load_rule_folder, sample.spec)
        folder = await asyncio.to_thread(parse_rule_folder, raw) if raw else None
        if folder and folder.system != sample.spec.rules:
            raise ValidationError("Bundled rules do not match the module")
        schema = (
            resolve_rule_schema(folder.system, title=folder.title, extra_doc_types=folder.doc_types)
            if folder
            else await self.rule_snapshots.document_schema(sample.spec.rules)
        )
        sources = await asyncio.to_thread(module_sources, sample.files, default_title=sample.spec.title)
        module = await asyncio.to_thread(parse_module_sources, sources, schema)
        asset_files = await asyncio.to_thread(parse_asset_manifest, sources.front, sample.asset_files)
        validate_module_assets(module.content, asset_files)
        world_files = await asyncio.to_thread(load_world_folder, sample.spec)
        library = (
            await asyncio.to_thread(parse_world_folder, sample.spec.world_folder, world_files) if world_files else None
        )
        content = module.content
        async with self.transaction():
            existing = await self.sample_installs.find(name)
            if existing and existing.version == edition:
                return existing
            content = await self._prepare_content(content, asset_files, sample.spec)
            if folder:
                snapshot = bundled_rule_snapshot(folder)
                active = await self.rule_snapshots.active(folder.system)
                if active and active.fingerprint in _PREVIOUS_DND_RULES:
                    await self.rule_service.install(folder)
                await self.rule_service.install_snapshot(snapshot)
                content = content.model_copy(update={"rule_snapshot_id": snapshot.id})
            if library:
                await self.world_service.install_edition(
                    library,
                    Origin(kind="sample", source_ref=sample.spec.world_folder),
                    previous_snapshot_id=_PREVIOUS_DND_WORLDS.get(existing.version) if existing else None,
                )
            for source in content.sources:
                if not library or source != library.binding:
                    raise ValidationError("Bundled module refers to a missing world edition")
            origin = Origin(kind="sample", source_ref=name)
            version = (
                await self.module_service.upgrade_sample(existing.module_version_id, content, origin)
                if existing
                else await self.module_service.install(content, origin=origin)
            )
            await self.sample_installs.add(
                name=name, version=edition, module_id=version.module_id, module_version_id=version.id
            )
            installed = await self.sample_installs.find(name)
            if installed is None:
                raise RuntimeError("Sample installation record missing")
        logger.info("sample %s installed version=%s module=%s", name, edition, installed.module_id)
        return installed

    async def upgrade_installed(self) -> None:
        """Upgrade factory installations of earlier sample versions to the current one."""
        for name in _UPGRADABLE:
            installed = await self.sample_installs.find(name)
            if installed and installed.version != _sample_version(name) and installed.version in _UPGRADE_FROM:
                await self.install(name)


__all__ = ["SAMPLE_VERSION", "SampleService"]
