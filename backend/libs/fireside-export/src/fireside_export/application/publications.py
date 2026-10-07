"""作品版本发布、固定公开阅读、撤回与取用；结构决策零模型调用。"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import logging
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from fireside_ioc import BaseService
from fireside_kernel.blobs import BlobRef
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.ids import ActId, BranchId, WorkId, WorkVersionId, WorldId, new_work_id, new_work_version_id

from fireside_export.application.compose import compose_tree
from fireside_export.application.projections import build_module_document, build_script_document
from fireside_export.domain.job import ExportKind, ExportOptions
from fireside_export.domain.ports import BlobReader, ExchangeDocument
from fireside_export.domain.publication import Work, WorkSource, WorkUse, WorkVersion
from fireside_export.domain.publication_ports import (
    PublicationArtifactStore,
    WorkInstaller,
    WorkRepository,
    WorkVersionRepository,
)
from fireside_export.renderers.bundle import BundleRenderer
from fireside_export.renderers.json_ import dump_document
from fireside_export.renderers.markdown import MarkdownRenderer
from fireside_export.schema import validate_exchange

if TYPE_CHECKING:
    from fireside_export.application.projections import ExportProjectionService

logger = logging.getLogger(__name__)


def _public_document(document: ExchangeDocument) -> ExchangeDocument:
    """阅读与完整取用快照分离；读者不会看到作者/主持/单角色资料。"""
    doc = copy.deepcopy(document)
    doc["facts"] = [
        f
        for f in doc.get("facts", ())
        if f.get("knowledge", {}).get("scope") == "common" and f.get("presentation") != "gm_notes"
    ]
    doc.pop("assets", None)
    doc.pop("annotations", None)
    doc["world"].pop("cover", None)
    for entity in doc.get("entities", ()):
        entity.pop("profile", None)
        entity.pop("avatar", None)
        entity.pop("avatar_ref", None)
    seats = {seat["id"]: seat.get("entity_id") for seat in doc.get("seats", ())}
    for act in doc.get("acts", ()):
        cast = {seats[s] for s in act.get("cast", ()) if seats.get(s)}
        act["events"] = [
            e
            for e in act.get("events", ())
            if e.get("scope") == "main"
            and e.get("kind") not in {"inner_monologue", "direction_note", "request", "ooc"}
            and cast.issubset(set(e.get("audience", ())))
        ]
        act["direction"] = None
        act["summary"] = None
        act["usage"] = None
        scene = act.get("scene")
        if scene:
            scene.pop("image", None)
            scene.pop("bgm", None)
    return doc


def _fingerprint(document: ExchangeDocument) -> str:
    content = {key: value for key, value in document.items() if key not in {"id", "generated_at", "generator"}}
    return hashlib.sha256(
        json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _clip_script_assets(document: ExchangeDocument) -> None:
    """截至幕的素材只能引用快照内目标；画像等直接引用仍保留。"""
    targets = {
        "world": {document["world"]["id"]},
        "entity": {item["id"] for item in document.get("entities", ())},
        "fact": {item["id"] for item in document.get("facts", ())},
        "channel": {document["channel"]["id"]},
        "act": {item["id"] for item in document.get("acts", ())},
    }
    referenced = {document["world"].get("cover")} | {entity.get("avatar") for entity in document.get("entities", ())}
    for act in document.get("acts", ()):
        scene = act.get("scene") or {}
        referenced.update((scene.get("image"), scene.get("bgm")))
    retained: list[dict[str, Any]] = []
    for asset in document.get("assets", ()):
        bindings = [
            binding
            for binding in asset.get("bindings", ())
            if binding["target_id"] in targets.get(binding["target_kind"], set())
        ]
        if bindings or asset["id"] in referenced:
            retained.append({**asset, "bindings": bindings})
    if retained:
        document["assets"] = retained
    else:
        document.pop("assets", None)


def _clip_script_annotations(document: ExchangeDocument) -> None:
    """批注引用与收线位置不能越过固定历史的截止幕。"""
    acts = {act["id"] for act in document["acts"]}
    events = {event["id"] for act in document["acts"] for event in act["events"]}
    facts = {fact["id"] for fact in document["facts"]}
    for annotation in document.get("annotations", ()):
        refs = annotation["refs"]
        refs["event_ids"] = [ref for ref in refs["event_ids"] if ref in events]
        refs["fact_ids"] = [ref for ref in refs["fact_ids"] if ref in facts]
        if annotation.get("resolved_act_id") and annotation["resolved_act_id"] not in acts:
            annotation.update(status="open", resolved_act_id=None)


class PublicationService(BaseService):
    clock: Clock
    works: WorkRepository
    work_versions: WorkVersionRepository
    publication_artifacts: PublicationArtifactStore
    blobs: BlobReader
    installer: WorkInstaller
    export_projection_service: ExportProjectionService

    async def get_work(self, work_id: WorkId) -> Work:
        work = await self.works.get(work_id)
        if work is None:
            raise NotFound("work", work_id)
        return work

    async def get_version(self, version_id: WorkVersionId) -> WorkVersion:
        version = await self.work_versions.get(version_id)
        if version is None:
            raise NotFound("work_version", version_id)
        return version

    async def create_work(
        self, *, kind: ExportKind, title: str, description: str, source: WorkSource
    ) -> tuple[Work, WorkVersion]:
        title = title.strip()
        if not title:
            raise ValidationError("请填写作品名称")
        now = self.clock.now()
        work = Work(
            id=new_work_id(), kind=kind, title=title, description=description.strip(), created_at=now, updated_at=now
        )
        await self.works.add(work)
        version = await self.publish_version(work.id, source)
        logger.info("work created id=%s kind=%s version=%s", work.id, kind, version.id)
        return work, version

    async def _snapshot(
        self, work: Work, source: WorkSource, version_id: WorkVersionId
    ) -> tuple[ExchangeDocument, WorldId, BranchId | None, ActId | None]:
        options = ExportOptions(include_usage=False, include_ooc=False, include_media="all")
        if work.kind == "module":
            if source.world_id is None or source.branch_id is not None or source.to_act_id is not None:
                raise ValidationError("保存模组需要选择世界")
            inputs = await self.export_projection_service.gather_module(source.world_id)
            if not inputs.entities and not inputs.facts:
                raise ValidationError("世界中没有可以保存的设定或实体")
            document = build_module_document(
                inputs, export_id=version_id, options=options, generated_at=self.clock.now()
            )
            return document, WorldId(inputs.world.id), None, None
        if source.branch_id is None:
            raise ValidationError("保存剧本需要选择版本线")
        script = await self.export_projection_service.gather_script(source.branch_id)
        if source.world_id is not None and source.world_id != script.world.id:
            raise ValidationError("所选世界和版本线不一致")
        lineage = list(script.lineage)
        if source.to_act_id is not None:
            chosen = next((act for act in lineage if act.id == source.to_act_id), None)
            if chosen is None:
                raise ValidationError("请选择该版本线中的已定稿幕")
            lineage = [act for act in lineage if act.depth <= chosen.depth]
        if not lineage:
            raise ValidationError("先定稿至少一幕，再保存剧本作品")
        tip = lineage[-1]
        act_ids = {act.id for act in lineage}
        facts = [
            replace(
                fact,
                terminated_at_depth=None
                if fact.terminated_at_depth is not None and fact.terminated_at_depth > tip.depth
                else fact.terminated_at_depth,
            )
            for fact in script.facts
            if fact.born_depth is None or fact.born_depth <= tip.depth
        ]
        script = replace(
            script,
            lineage=lineage,
            records={key: value for key, value in script.records.items() if key in act_ids},
            events=[event for event in script.events if event.act_id in act_ids],
            facts=facts,
            sub_channels=[sub for sub in script.sub_channels if sub.act_id in act_ids],
            annotations=[annotation for annotation in script.annotations if annotation.act_id in act_ids],
        )
        document = build_script_document(script, export_id=version_id, options=options, generated_at=self.clock.now())
        _clip_script_assets(document)
        _clip_script_annotations(document)
        return document, WorldId(script.world.id), BranchId(script.branch.id), ActId(tip.id)

    async def publish_version(self, work_id: WorkId, source: WorkSource) -> WorkVersion:
        work = await self.get_work(work_id)
        version_id = new_work_version_id()
        document, world_id, branch_id, to_act_id = await self._snapshot(work, source, version_id)
        errors = await asyncio.to_thread(validate_exchange, document)
        if errors:
            raise ValidationError("作品快照格式不正确", {"path": errors[0].json_path})
        fingerprint = await asyncio.to_thread(_fingerprint, document)
        previous = list(await self.work_versions.for_work(work_id))
        if any(version.fingerprint == fingerprint for version in previous):
            raise PreconditionFailed(ErrorCode.E_PUBLICATION_DUPLICATE, "这个内容已经保存为作品版本")
        # 素材必须有字节；固定版本不能以临时源文件作为后续取用的依赖。
        for asset in document.get("assets", ()):
            data = await asyncio.to_thread(self.blobs.read, BlobRef(asset["sha256"]))
            if hashlib.sha256(data).hexdigest() != asset["sha256"]:
                raise ValidationError("作品素材内容校验未通过")
        bundle = await BundleRenderer(self.blobs).render(document, None, ExportOptions())
        public = await asyncio.to_thread(_public_document, document)
        reading = await MarkdownRenderer().render(
            public,
            await asyncio.to_thread(
                compose_tree,
                public,
                ExportOptions(
                    include_author_notes=False, reveal_private_scenes=False, gm_notes=False, include_usage=False
                ),
            ),
            ExportOptions(),
        )
        document_ref = await asyncio.to_thread(
            self.publication_artifacts.put,
            version_id,
            "document.json",
            await asyncio.to_thread(dump_document, document),
            "application/json",
        )
        bundle_ref = await asyncio.to_thread(
            self.publication_artifacts.put, version_id, "bundle.zip", bundle.data, "application/zip"
        )
        reading_ref = await asyncio.to_thread(
            self.publication_artifacts.put, version_id, "reading.md", reading.data, "text/markdown"
        )
        now = self.clock.now()
        version = WorkVersion(
            id=version_id,
            work_id=work_id,
            number=max((item.number for item in previous), default=0) + 1,
            status="published",
            created_at=now,
            world_id=world_id,
            branch_id=branch_id,
            to_act_id=to_act_id,
            acts_count=len(document.get("acts", ())),
            fingerprint=fingerprint,
            document_ref=document_ref,
            bundle_ref=bundle_ref,
            reading_ref=reading_ref,
        )
        await self.work_versions.add(version)
        await self.works.touch(work_id, now)
        logger.info("work version published work=%s version=%s number=%d", work_id, version.id, version.number)
        return version

    async def read_version(self, version_id: WorkVersionId) -> str:
        version = await self.get_version(version_id)
        return (await asyncio.to_thread(self.publication_artifacts.read, version.reading_ref)).decode("utf-8")

    async def withdraw(self, version_id: WorkVersionId) -> WorkVersion:
        version = await self.get_version(version_id)
        if version.status == "withdrawn":
            return version
        version = replace(version, status="withdrawn", withdrawn_at=self.clock.now())
        await self.work_versions.withdraw(version)
        return version

    async def use(self, version_id: WorkVersionId, *, title: str | None = None) -> WorkUse:
        version = await self.get_version(version_id)
        if version.status == "withdrawn":
            raise PreconditionFailed(ErrorCode.E_PUBLICATION_WITHDRAWN, "这个版本已撤回，请选择其它版本")
        bundle = await asyncio.to_thread(self.publication_artifacts.read, version.bundle_ref)
        return await self.installer.install(version, bundle, title=title)
