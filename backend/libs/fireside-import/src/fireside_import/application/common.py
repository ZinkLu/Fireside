"""导入器共用：建 job、写世界层设定、判重与结构冲突（11-import.md §4.2）。零模型。"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from typing import TYPE_CHECKING, cast

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.events import EventCollector, ImportProgressed
from fireside_kernel.ids import EntityId, ImportId, WorldId, new_import_id, new_import_item_id
from fireside_kernel.text import normalize_name
from fireside_kernel.triple import Triple
from fireside_world.domain.model import Entity, Fact, FactDraft, Knowledge, Provenance
from fireside_world.domain.ports import FactRepository
from fireside_world.domain.predicates import DEFAULT_REGISTRY

from fireside_import.domain.job import (
    ImportItem,
    ImportJob,
    ImportKind,
    ImportMode,
    ImportSource,
    ItemConflict,
    ItemReason,
    ItemStatus,
    PolicySnapshot,
    ProposedEntity,
    ProposedFact,
    SourceKind,
)
from fireside_import.domain.normalize import entity_dedupe_key, fact_dedupe_key
from fireside_import.domain.ports import ImportRepository

if TYPE_CHECKING:
    from fireside_world.application.entities import EntityService
    from fireside_world.application.facts import FactService
    from fireside_world.application.queries import WorldQueryService

logger = logging.getLogger(__name__)


def make_item(
    job: ImportJob,
    now: datetime,
    *,
    entity: ProposedEntity | None = None,
    fact: ProposedFact | None = None,
    status: ItemStatus = "proposed",
    reason: ItemReason | None = None,
    conflict: ItemConflict | None = None,
    created_ref: str | None = None,
    chunk_index: int | None = None,
    source_excerpt: str | None = None,
) -> ImportItem:
    if entity is not None:
        key = entity_dedupe_key(entity.kind, entity.name)
        return ImportItem(
            id=new_import_item_id(),
            job_id=job.id,
            kind="entity",
            entity=entity,
            chunk_index=chunk_index,
            source_excerpt=source_excerpt,
            dedupe_key=key,
            status=status,
            reason=reason,
            conflict=conflict,
            created_ref=created_ref,
            created_at=now,
        )
    if fact is None:
        raise ValueError("make_item needs an entity or a fact")
    return ImportItem(
        id=new_import_item_id(),
        job_id=job.id,
        kind="fact",
        fact=fact,
        chunk_index=chunk_index,
        source_excerpt=source_excerpt,
        dedupe_key=fact_dedupe_key(fact.statement),
        status=status,
        reason=reason,
        conflict=conflict,
        created_ref=created_ref,
        created_at=now,
    )


class NameIndex:
    """(kind, normalize_name) 与别名 → entity id；也提供不分 kind 的名字 → id（解析三元组用）。"""

    def __init__(self, entities: Iterable[Entity] = ()) -> None:
        self.by_key: dict[tuple[str, str], str] = {}
        self.by_name: dict[str, str] = {}
        self.kind_of: dict[str, str] = {}
        for e in entities:
            if e.status == "active":
                self.add(e.id, e.kind, e.name, e.aliases)

    def add(self, eid: str, kind: str, name: str, aliases: Iterable[str] = ()) -> None:
        self.kind_of[eid] = kind
        for s in (name, *aliases):
            if s:
                self.by_key.setdefault((kind, normalize_name(s)), eid)
                self.by_name.setdefault(normalize_name(s), eid)

    def match(self, kind: str, name: str, aliases: Iterable[str] = ()) -> str | None:
        for s in (name, *aliases):
            hit = self.by_key.get((kind, normalize_name(s)))
            if hit:
                return hit
        return None

    def resolve(self, name: str | None) -> str | None:
        return self.by_name.get(normalize_name(name)) if name else None


def import_provenance(job: ImportJob, source_id: str | None) -> Provenance:
    return Provenance(kind="import", author_role="importer", import_job_id=job.id, import_source_id=source_id)


def resolve_by_name(p: ProposedFact, names: NameIndex) -> Triple | None:
    sb = p.structured_by_name
    if sb is None:
        return None
    subj = names.resolve(sb.subject_name)
    if subj is None:
        logger.info("structured subject %r unresolved; fact kept without triple", sb.subject_name)
        return None
    obj: EntityId | dict[str, str]
    if sb.object_name:
        resolved = names.resolve(sb.object_name)
        if resolved is None:
            spec = DEFAULT_REGISTRY.get(sb.predicate)
            if spec is not None and spec.object_kind == "entity":
                logger.info("structured object %r unresolved; fact kept without triple", sb.object_name)
                return None
            obj = {"literal": sb.object_name}
        else:
            obj = EntityId(resolved)
    elif sb.literal is not None:
        obj = {"literal": sb.literal}
    else:
        return None
    return Triple(subject=EntityId(subj), predicate=sb.predicate, object=obj, qualifier=sb.qualifier)


def structural_conflict(world_facts: Sequence[Fact], t: Triple | None) -> Fact | None:
    """单值谓词：同 (subject, predicate) 的生效世界层 fact 且宾语不同 → 冲突（零模型，03 §10）。"""
    if t is None or not DEFAULT_REGISTRY.is_single_valued(t.predicate):
        return None
    for f in world_facts:
        s = f.structured
        if s and s.subject == t.subject and s.predicate == t.predicate and s.object_key() != t.object_key():
            return f
    return None


def remap_triple(d: Mapping[str, object] | None, remap: Mapping[str, str]) -> Triple | None:
    if not d:
        return None
    subj = remap.get(str(d.get("subject") or ""))
    if subj is None:
        logger.warning("triple subject %s not in document entities; triple dropped", d.get("subject"))
        return None
    raw = d.get("object")
    obj: EntityId | dict[str, str]
    if isinstance(raw, str):
        if raw not in remap:
            logger.warning("triple object %s not in document entities; triple dropped", raw)
            return None
        obj = EntityId(remap[raw])
    elif isinstance(raw, Mapping):
        lit = cast("Mapping[str, object]", raw).get("literal")
        if not isinstance(lit, str):
            return None
        obj = {"literal": lit}
    else:
        return None
    q = d.get("qualifier")
    return Triple(
        subject=EntityId(subj),
        predicate=str(d.get("predicate")),
        object=obj,
        qualifier=q if isinstance(q, str) else None,
    )


class ImportCommonService(BaseService):
    """导入器共用的写入与判重：建 job、发进度、写实体与世界层设定。"""

    clock: Clock
    imports: ImportRepository
    facts: FactRepository
    collector: EventCollector
    entity_service: EntityService
    fact_service: FactService
    world_query_service: WorldQueryService

    def new_job(
        self,
        *,
        kind: ImportKind,
        mode: ImportMode,
        filename: str,
        data: bytes,
        mime: str,
        world_id: WorldId | None = None,
        allow_pdf: bool = False,
        title: str | None = None,
        source_kind: SourceKind = "rulebook",
    ) -> ImportJob:
        now = self.clock.now()
        job = ImportJob(
            id=new_import_id(),
            kind=kind,
            mode=mode,
            source=ImportSource(
                filename=filename, mime=mime, size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest()
            ),
            world_id=world_id,
            title=title,
            policy_snapshot=PolicySnapshot(allow_pdf=allow_pdf, source_kind=source_kind),
            created_at=now,
            updated_at=now,
        )
        logger.info(
            "import job created id=%s kind=%s mode=%s file=%s bytes=%d", job.id, kind, mode, filename, len(data)
        )
        return job

    async def get_job(self, job_id: ImportId) -> ImportJob:
        job = await self.imports.get_job(job_id)
        if job is None:
            raise NotFound("import", job_id)
        return job

    def progress(self, job: ImportJob, stage: str) -> None:
        logger.debug(
            "import progress job=%s stage=%s done=%d/%d",
            job.id,
            stage,
            job.stats.chunks_done + job.stats.chunks_failed,
            job.stats.chunks_total,
        )
        self.collector.collect(
            ImportProgressed(
                import_id=job.id,
                world_id=job.world_id,
                done=job.stats.chunks_done + job.stats.chunks_failed,
                total=job.stats.chunks_total,
                stage=stage,
            )
        )

    async def create_entity_from(self, world_id: WorldId, p: ProposedEntity) -> Entity:
        profile = p.profile if p.kind == "character" else None
        name = p.name
        e: Entity | None = None
        for attempt in range(5):
            try:
                e = await self.entity_service.create_entity(
                    world_id,
                    kind=p.kind,
                    name=name,
                    aliases=list(p.aliases),
                    summary=p.summary,
                    attributes=dict(p.attributes),
                    profile=profile,
                )
                break
            except ValidationError as exc:
                if "conflict_entity_id" not in exc.details or attempt == 4:
                    raise
                logger.warning("entity name %r already used in world %s; renaming", name, world_id)
                name = f"{p.name}（{attempt + 2}）"
        if e is None:  # pragma: no cover - 循环要么 break 要么抛出
            raise ValidationError("实体名字冲突", {"name": p.name})
        if p.status == "archived":
            e = await self.entity_service.archive_entity(e.id)
        logger.debug("import entity created id=%s world=%s kind=%s name=%r", e.id, world_id, e.kind, e.name)
        return e

    async def write_fact(
        self,
        job: ImportJob,
        world_id: WorldId,
        p: ProposedFact,
        *,
        structured: Triple | None,
        known_by: Sequence[EntityId] = (),
    ) -> Fact:
        """layer 由提案给出（规则书 / 模组固定 world）；provenance 固定 import + importer（INV-5，零判断）。"""
        scope = p.scope
        known = tuple(dict.fromkeys(k for k in known_by if k)) if scope == "secret" else ()
        draft = FactDraft(
            world_id=world_id,
            layer=p.layer,
            channel_id=p.channel_id if p.layer == "channel" else None,
            born_act_id=p.born_act_id if p.layer == "channel" else None,
            statement=p.statement,
            structured=structured,
            knowledge=Knowledge(scope=scope, known_by=known),
            presentation=p.presentation,
            tags=tuple(p.tags),
            provenance=import_provenance(job, p.source_id),
        )
        try:
            return await self.fact_service.create_fact(draft)
        except ValidationError as exc:
            if structured is None and not known:
                raise
            logger.warning(
                "fact %r failed validation (%s); retrying without triple / unknown knowers", p.statement, exc.message
            )
            valid_known = tuple([k for k in known if await self.entity_service.is_active_character(world_id, k)])
            return await self.fact_service.create_fact(
                replace(draft, structured=None, knowledge=Knowledge(scope=scope, known_by=valid_known))
            )

    async def effective_world_facts(self, world_id: WorldId) -> list[Fact]:
        return [
            f for f in await self.world_query_service.effective_facts_query(world_id, None, None) if f.layer == "world"
        ]

    async def duplicate_of(self, world_id: WorldId, p: ProposedFact) -> Fact | None:
        if p.source_id:
            f = await self.facts.by_import_source_id(world_id, p.source_id)
            if f is not None:
                return f
        return await self.facts.by_statement_hash(world_id, fact_dedupe_key(p.statement))
