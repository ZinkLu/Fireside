"""Install a bundled adventure, its rules and its public library atomically."""

from __future__ import annotations

import asyncio
import logging

from fireside_ioc import BaseService
from fireside_kernel.errors import ValidationError
from fireside_kernel.repositories import TransactionScope

from fireside.module.service.modules import ModuleService
from fireside.rule.service.rules import RuleService, bundled_rule_snapshot, parse_rule_folder
from fireside.samples.play import load_play_sample, load_rule_folder, load_world_folder
from fireside.store.repos.rules import SqlRuleRepository
from fireside.store.repos.settings import SqlSampleInstallRepository
from fireside.world.markdown.module import parse_module_files
from fireside.world.markdown.world import parse_world_folder
from fireside.world.service.worlds import WorldService
from fireside_models.rule import resolve_rule_schema
from fireside_models.samples import SampleInstall
from fireside_models.world import Origin

logger = logging.getLogger(__name__)

SAMPLE_VERSION = "4"
# Only replace an editable rule that still matches a distributed edition.
_PREVIOUS_DND_RULES = {
    "9f991b82dc00bad596d2f9e8674f2ac42a9e70803a8295fc7098bc9f633a402d",  # v2
    "fbde53febb6124f45abd1d5696c5f89f418b5b1b70409fb62c89129390ff5ec1",  # v3
}
_V3_DND_WORLD = "b447e924b3581450cc683ee04bc46c89e7cdda2fc6f6257c9fd0e45a1a1b17f1"
#: Bundled adventures whose installations from these earlier sample versions upgrade on service start.
_UPGRADABLE = ("sunken-belfry", "spring-pavilion")
_UPGRADE_FROM = frozenset({"2", "3"})


class SampleService(BaseService):
    """Install bundled adventures and keep factory installations on the current sample version."""

    sample_installs: SqlSampleInstallRepository
    rule_snapshots: SqlRuleRepository
    rule_service: RuleService
    world_service: WorldService
    module_service: ModuleService
    transaction: TransactionScope

    async def current(self, name: str) -> SampleInstall | None:
        """Return the installation of the current sample version, or None when absent or outdated."""
        installed = await self.sample_installs.find(name)
        return installed if installed and installed.version == SAMPLE_VERSION else None

    async def install(self, name: str) -> SampleInstall:
        """Install or upgrade a bundled adventure with its rules and public library in one transaction."""
        existing = await self.sample_installs.find(name)
        if existing and existing.version == SAMPLE_VERSION:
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
        module = await asyncio.to_thread(
            parse_module_files, sample.files, default_title=sample.spec.title, schema=schema
        )
        world_files = await asyncio.to_thread(load_world_folder, sample.spec)
        library = (
            await asyncio.to_thread(parse_world_folder, sample.spec.world_folder, world_files) if world_files else None
        )
        content = module.content
        async with self.transaction():
            existing = await self.sample_installs.find(name)
            if existing and existing.version == SAMPLE_VERSION:
                return existing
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
                    previous_snapshot_id=_V3_DND_WORLD if existing and existing.version == "3" else None,
                )
            for source in content.sources:
                if not library or source != library.binding:
                    raise ValidationError("Bundled module refers to a missing world edition")
            origin = Origin(kind="sample", source_ref=name)
            version = (
                await self.module_service.upgrade_sample(existing.module_version_id, content, origin)
                if existing
                else await self.module_service.install(content, origin=origin, label="Sample")
            )
            await self.sample_installs.add(
                name=name, version=SAMPLE_VERSION, module_id=version.module_id, module_version_id=version.id
            )
            installed = await self.sample_installs.find(name)
            if installed is None:
                raise RuntimeError("Sample installation record missing")
        logger.info("sample %s installed version=%s module=%s", name, SAMPLE_VERSION, installed.module_id)
        return installed

    async def upgrade_installed(self) -> None:
        """Upgrade factory installations of earlier sample versions to the current one."""
        for name in _UPGRADABLE:
            installed = await self.sample_installs.find(name)
            if installed and installed.version in _UPGRADE_FROM:
                await self.install(name)


__all__ = ["SAMPLE_VERSION", "SampleService"]
