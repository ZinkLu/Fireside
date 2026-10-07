"""ModuleLoader：加载 Fireside 交换文档（kind=module，.json 或 .zip bundle）（11-import.md §4.3）。

- 新世界：全部 id 重新分配，``provenance.import_source_id`` 保留源 id；``World.origin = imported``。
- 合并：按 (kind, 名字 / 别名) 匹配实体；fact 以 source_id / 语句哈希判重（重复 → rejected(duplicate)），
  单值谓词冲突 → conflicted 等人裁决；其余直接落库。
- **绝不**创建任何 event / 终止记录 / channel / branch（INV-4，AC-IMP-02）。零模型调用。
- bundle 内素材经 ``AssetRestorer`` 还原（CONVENTIONS §5.7）；缺字节 → ``stats.assets_missing``，不阻塞。
- 解压 / 解析 / 校验 / 存原件都是阻塞或 CPU 操作：经 ``asyncio.to_thread``。用例不开事务（组合层 ``@transaction``）。
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.ids import EntityId, WorldId
from fireside_world.domain.model import Origin, ProfilePatch
from fireside_world.domain.ports import EntityRepository, WorldRepository

from fireside_import.application.common import NameIndex, make_item, remap_triple, structural_conflict
from fireside_import.domain.errors import invalid, too_large
from fireside_import.domain.job import ImportItem, ImportJob, ImportMode, ItemConflict, ProposedEntity, ProposedFact
from fireside_import.domain.normalize import decode_text
from fireside_import.domain.ports import AssetRestorer, ExchangeSchema, FileStore, ImportRepository

if TYPE_CHECKING:
    from fireside_world.application.entities import EntityService
    from fireside_world.application.worlds import WorldService

    from fireside_import.application.common import ImportCommonService

logger = logging.getLogger(__name__)

SUPPORTED_MAJOR = 1


@dataclass(frozen=True, kw_only=True)
class LoadResult:
    job: ImportJob
    world_id: WorldId
    hint: str | None = None


@dataclass(frozen=True, kw_only=True)
class ParsedUpload:
    """解析后的上传：交换文档（线上格式，JSON 对象）+ bundle 里的素材字节（``assets/…`` → bytes）。"""

    doc: dict[str, Any]
    blobs: dict[str, bytes]


def _parse(data: bytes, filename: str) -> ParsedUpload:
    blobs: dict[str, bytes] = {}
    if data[:2] == b"PK" or filename.lower().endswith(".zip"):
        try:
            zf = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise invalid("压缩包已损坏", {"filename": filename}) from exc
        names = set(zf.namelist())
        if "document.json" not in names:
            raise invalid("压缩包里没有 document.json", {"filename": filename})
        raw = zf.read("document.json")
        for n in names:
            if n.startswith("assets/") and not n.endswith("/"):
                blobs[n] = zf.read(n)
        logger.info("bundle opened file=%s assets=%d", filename, len(blobs))
    else:
        raw = data
    try:
        doc = json.loads(decode_text(raw, filename=filename))
    except json.JSONDecodeError as exc:
        raise invalid("文件不是合法的 JSON", {"filename": filename, "line": exc.lineno, "column": exc.colno}) from exc
    if not isinstance(doc, dict):
        raise invalid("交换文档必须是 JSON 对象", {"filename": filename})
    return ParsedUpload(doc=cast("dict[str, Any]", doc), blobs=blobs)


def check_document(doc: Mapping[str, Any], schema: ExchangeSchema) -> None:
    errors = list(schema.validate(doc))
    if errors:
        logger.info("exchange document rejected by schema errors=%d", len(errors))
        raise invalid(
            f"文档格式不正确：{errors[0].json_path} {errors[0].message}",
            {"errors": [{"path": e.json_path, "message": e.message} for e in errors[:50]]},
        )
    ver = str(doc.get("fireside_exchange", ""))
    try:
        major = int(ver.split(".", 1)[0])
    except ValueError:
        major = -1
    if major != SUPPORTED_MAJOR:
        raise invalid(f"不支持的文档版本 {ver}", {"fireside_exchange": ver, "supported_major": SUPPORTED_MAJOR})


def _opt_str(v: object) -> str | None:
    return v if isinstance(v, str) else None


def _profile(p: object) -> ProfilePatch | None:
    if not isinstance(p, Mapping) or not p:
        return None
    m = cast("Mapping[str, Any]", p)
    beliefs = m.get("initial_beliefs")
    sheet = m.get("sheet")
    return ProfilePatch(
        persona=_opt_str(m.get("persona")),
        voice=_opt_str(m.get("voice")),
        motivation=_opt_str(m.get("motivation")),
        initial_beliefs=tuple(str(b) for b in beliefs) if isinstance(beliefs, list) else None,
        play_notes=_opt_str(m.get("play_notes")),
        sheet=dict(cast("Mapping[str, Any]", sheet)) if isinstance(sheet, Mapping) else None,
    )


def _proposed_entity(e: Mapping[str, Any]) -> ProposedEntity:
    return ProposedEntity(
        source_id=e.get("id"),
        kind=e["kind"],
        name=e["name"],
        aliases=tuple(e.get("aliases") or ()),
        summary=e.get("summary") or "",
        attributes=dict(e.get("attributes") or {}),
        profile=_profile(e.get("profile")),
        status="archived" if e.get("status") == "archived" else "active",
    )


def _proposed_fact(f: Mapping[str, Any], remap: Mapping[str, str], char_ids: set[str]) -> ProposedFact:
    k = f.get("knowledge") or {}
    known = tuple(EntityId(remap[x]) for x in k.get("known_by") or () if x in remap and remap[x] in char_ids)
    pres = f.get("presentation")
    return ProposedFact(
        source_id=f.get("id"),
        statement=f["statement"],
        structured=remap_triple(f.get("structured"), remap),
        scope="secret" if k.get("scope") == "secret" else "common",
        known_by=known,
        presentation=pres if pres in ("boxed", "gm_notes") else None,
        tags=tuple(f.get("tags") or ()),
        layer="world",
    )


class ModuleLoaderService(BaseService):
    """加载模组交换文档（新世界或合并进既有世界）。"""

    clock: Clock
    entities: EntityRepository
    imports: ImportRepository
    worlds: WorldRepository
    schema: ExchangeSchema
    import_common_service: ImportCommonService
    entity_service: EntityService
    world_service: WorldService

    async def _target_world(
        self, doc: Mapping[str, Any], into_world_id: WorldId | None
    ) -> tuple[WorldId, NameIndex, str | None]:
        """新世界：创建并提示同源重复导入；合并：校验目标世界存在并建名字索引。"""
        if into_world_id is not None:
            await self.world_service.get_world(into_world_id)
            return into_world_id, NameIndex(await self.entities.list(into_world_id)), None
        hint = None
        same = [
            w for w in await self.worlds.list() if w.origin.kind == "imported" and w.origin.source_ref == doc.get("id")
        ]
        if same:
            hint = f"已存在来源相同的世界 {same[0].id}"
            logger.info("module source already imported before as world=%s", same[0].id)
        wd = doc["world"]
        w = await self.world_service.create_world(
            name=wd["name"],
            description=wd.get("description") or "",
            origin=Origin(kind="imported", source_ref=str(doc.get("id"))),
            license_note=wd.get("license_note"),
        )
        return w.id, NameIndex(), hint

    async def _import_entities(
        self,
        doc: Mapping[str, Any],
        job: ImportJob,
        now: datetime,
        *,
        world_id: WorldId,
        mode: ImportMode,
        names: NameIndex,
        remap: dict[str, str],
        char_ids: set[str],
        items: list[ImportItem],
    ) -> int:
        """合并模式下同名实体复用（rejected=duplicate），其余新建；填充 remap / char_ids / items，返回新建数。"""
        created = 0
        for e in doc.get("entities") or ():
            p = _proposed_entity(e)
            existing = names.match(p.kind, p.name, p.aliases) if mode == "merge" else None
            if existing:
                remap[e["id"]] = existing
                items.append(make_item(job, now, entity=p, status="rejected", reason="duplicate", created_ref=existing))
            else:
                ne = await self.import_common_service.create_entity_from(world_id, p)
                names.add(ne.id, ne.kind, ne.name, ne.aliases)
                remap[e["id"]] = ne.id
                created += 1
                items.append(make_item(job, now, entity=p, status="accepted", created_ref=ne.id))
            if p.kind == "character":
                char_ids.add(remap[e["id"]])
        return created

    async def _import_facts(
        self,
        doc: Mapping[str, Any],
        job: ImportJob,
        now: datetime,
        *,
        world_id: WorldId,
        mode: ImportMode,
        remap: dict[str, str],
        char_ids: set[str],
        items: list[ImportItem],
    ) -> tuple[int, int, int]:
        """返回 (新建, 冲突, 重复)；合并模式下判重与单值谓词冲突。"""
        merge = mode == "merge"
        world_facts = await self.import_common_service.effective_world_facts(world_id) if merge else []
        created = conflicted = rejected = 0
        for f in doc.get("facts") or ():
            p = _proposed_fact(f, remap, char_ids)
            if merge:
                dup = await self.import_common_service.duplicate_of(world_id, p)
                if dup is not None:
                    items.append(make_item(job, now, fact=p, status="rejected", reason="duplicate", created_ref=dup.id))
                    rejected += 1
                    continue
                clash = structural_conflict(world_facts, p.structured)
                if clash is not None:
                    items.append(
                        make_item(
                            job, now, fact=p, status="conflicted", conflict=ItemConflict(existing_fact_id=clash.id)
                        )
                    )
                    conflicted += 1
                    continue
            nf = await self.import_common_service.write_fact(
                job, world_id, p, structured=p.structured, known_by=p.known_by
            )
            remap[str(f.get("id"))] = nf.id
            created += 1
            items.append(make_item(job, now, fact=p, status="accepted", created_ref=nf.id))
            if merge:
                world_facts.append(nf)
        return created, conflicted, rejected

    async def load_module(
        self,
        data: bytes,
        *,
        filename: str = "module.json",
        into_world_id: WorldId | None = None,
        restorer: AssetRestorer | None = None,
        files: FileStore | None = None,
        max_upload_mb: int | None = None,
    ) -> LoadResult:
        if max_upload_mb is not None and len(data) > max_upload_mb * 1024 * 1024:
            raise too_large(max_upload_mb, len(data))
        parsed = await asyncio.to_thread(_parse, data, filename)
        doc, blobs = parsed.doc, parsed.blobs
        await asyncio.to_thread(check_document, doc, self.schema)
        if doc.get("kind") != "module":
            raise invalid("这是一份剧本，请从剧本导入入口加载", {"kind": doc.get("kind")})
        mode: ImportMode = "merge" if into_world_id else "new_world"
        mime = "application/zip" if blobs or filename.lower().endswith(".zip") else "application/json"
        logger.info("load module file=%s mode=%s into=%s bytes=%d", filename, mode, into_world_id, len(data))
        job = self.import_common_service.new_job(kind="module", mode=mode, filename=filename, data=data, mime=mime)
        if files is not None:
            ref = await asyncio.to_thread(
                files.put, job.id, "source" + (".zip" if mime == "application/zip" else ".json"), data, mime
            )
            job = replace(job, source=replace(job.source, stored_ref=ref))
        now = self.clock.now()
        world_id, names, hint = await self._target_world(doc, into_world_id)
        job = replace(job, world_id=world_id, hint=hint)
        await self.imports.add_job(job)

        items: list[ImportItem] = []
        remap: dict[str, str] = {doc["world"]["id"]: world_id}
        char_ids: set[str] = set()
        created_entities = await self._import_entities(
            doc, job, now, world_id=world_id, mode=mode, names=names, remap=remap, char_ids=char_ids, items=items
        )
        created_facts, conflicted, rejected = await self._import_facts(
            doc, job, now, world_id=world_id, mode=mode, remap=remap, char_ids=char_ids, items=items
        )
        await self.imports.add_items(items)

        restored, missing = await self._restore_assets(
            doc, blobs, world_id=world_id, job=job, remap=remap, restorer=restorer
        )
        job = job.with_stats(
            self.clock.now(),
            entities_created=created_entities,
            facts_created=created_facts,
            items_accepted=sum(1 for i in items if i.status == "accepted"),
            items_rejected=rejected + sum(1 for i in items if i.kind == "entity" and i.status == "rejected"),
            items_conflicted=conflicted,
            assets_restored=restored,
            assets_missing=missing,
        )
        job = job.to("proposed" if conflicted else "done", self.clock.now())
        await self.imports.update_job(job)
        logger.info(
            "module loaded job=%s world=%s mode=%s entities=%d facts=%d duplicates=%d conflicts=%d "
            "assets=%d missing=%d",
            job.id,
            world_id,
            mode,
            created_entities,
            created_facts,
            rejected,
            conflicted,
            restored,
            missing,
        )
        return LoadResult(job=job, world_id=world_id, hint=hint)

    async def _restore_assets(
        self,
        doc: Mapping[str, Any],
        blobs: Mapping[str, bytes],
        *,
        world_id: WorldId,
        job: ImportJob,
        remap: dict[str, str],
        restorer: AssetRestorer | None,
    ) -> tuple[int, int]:
        assets = [cast("Mapping[str, Any]", a) for a in doc.get("assets") or () if isinstance(a, Mapping)]
        if not assets:
            return 0, 0
        restored = missing = 0
        asset_remap: dict[str, str] = {}
        for a in assets:
            asset_id = str(a.get("id") or "")
            data = blobs.get(str(a.get("filename") or ""))
            if data is None:
                missing += 1
                logger.info("asset bytes missing job=%s asset=%s", job.id, asset_id)
            if restorer is None:
                continue
            try:
                new_id = await restorer(world_id, a, data, import_job_id=job.id, id_remap=dict(remap))
            except Exception:  # noqa: BLE001 - 素材只是装饰，不阻塞世界与设定落库
                logger.exception("asset restore failed job=%s asset=%s", job.id, asset_id)
                continue
            if new_id:
                asset_remap[asset_id] = new_id
                remap[asset_id] = new_id
                if data is not None:
                    restored += 1
                logger.debug("asset restored job=%s asset=%s → %s", job.id, asset_id, new_id)
        if restorer is None:
            logger.warning("no AssetRestorer configured; %d asset(s) in document ignored", len(assets))
        await self._relink_avatars(doc, remap, asset_remap)
        return restored, missing

    async def _relink_avatars(
        self, doc: Mapping[str, Any], remap: Mapping[str, str], asset_remap: Mapping[str, str]
    ) -> None:
        for e in doc.get("entities") or ():
            av = e.get("avatar")
            if av and av in asset_remap and e["id"] in remap:
                await self.entity_service.update_entity(EntityId(remap[e["id"]]), avatar_ref=asset_remap[av])
