"""Install a bundled adventure, its rules and its public library atomically."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import TYPE_CHECKING

from fireside_kernel.errors import ValidationError

from fireside.module.service.modules import ModuleService
from fireside.rule.service.rules import RuleService, bundled_rule_snapshot, parse_rule_folder
from fireside.samples.play import load_play_sample, load_rule_folder, load_world_folder
from fireside.store.orm.transaction import transaction_scope
from fireside.world.markdown.module import parse_module_files
from fireside.world.markdown.world import parse_world_folder
from fireside.world.service.worlds import WorldService
from fireside_models.rule import resolve_rule_schema
from fireside_models.samples import SampleInstall
from fireside_models.world import Origin

if TYPE_CHECKING:
    from fireside.server.container import Container

SAMPLE_VERSION = "4"
# Only replace an editable rule that still matches a distributed edition.
_PREVIOUS_DND_RULES = {
    "9f991b82dc00bad596d2f9e8674f2ac42a9e70803a8295fc7098bc9f633a402d",  # v2
    "fbde53febb6124f45abd1d5696c5f89f418b5b1b70409fb62c89129390ff5ec1",  # v3
}
_V3_DND_WORLD = "b447e924b3581450cc683ee04bc46c89e7cdda2fc6f6257c9fd0e45a1a1b17f1"


async def install_play_sample(c: Container, name: str) -> SampleInstall:
    existing = await c.repos.sample_installs.find(name)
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
        else await c.repos.rule_snapshots.document_schema(sample.spec.rules)
    )
    module = await asyncio.to_thread(parse_module_files, sample.files, default_title=sample.spec.title, schema=schema)
    world_files = await asyncio.to_thread(load_world_folder, sample.spec)
    library = (
        await asyncio.to_thread(parse_world_folder, sample.spec.world_folder, world_files) if world_files else None
    )
    content = module.content
    async with transaction_scope():
        existing = await c.repos.sample_installs.find(name)
        if existing and existing.version == SAMPLE_VERSION:
            return existing
        if folder:
            service = await c.load(RuleService)
            snapshot = bundled_rule_snapshot(folder)
            active = await c.repos.rule_snapshots.active(folder.system)
            if active and active.fingerprint in _PREVIOUS_DND_RULES:
                await service.install(folder)
            await service.install_snapshot(snapshot)
            content = replace(content, rule_snapshot_id=snapshot.id)
        if library:
            await (await c.load(WorldService)).install_edition(
                library,
                Origin(kind="sample", source_ref=sample.spec.world_folder),
                previous_snapshot_id=_V3_DND_WORLD if existing and existing.version == "3" else None,
            )
        for source in content.sources:
            if not library or source != library.binding:
                raise ValidationError("Bundled module refers to a missing world edition")
        modules = await c.load(ModuleService)
        origin = Origin(kind="sample", source_ref=name)
        version = (
            await modules.upgrade_sample(existing.module_version_id, content, origin)
            if existing
            else await modules.install(content, origin=origin, label="Sample")
        )
        await c.repos.sample_installs.add(
            name=name, version=SAMPLE_VERSION, module_id=version.module_id, module_version_id=version.id
        )
        installed = await c.repos.sample_installs.find(name)
        if installed is None:
            raise RuntimeError("Sample installation record missing")
        return installed


async def upgrade_installed_samples(c: Container) -> None:
    if c.db.read_only:
        return
    for name in ("sunken-belfry", "spring-pavilion"):
        installed = await c.repos.sample_installs.find(name)
        if installed and installed.version in {"2", "3"}:
            await install_play_sample(c, name)
