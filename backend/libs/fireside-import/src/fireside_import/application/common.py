"""导入器共用：建 job、写世界层设定、判重与结构冲突（11-import.md §4.2）。零模型。"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from typing import Any

from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.events import ImportProgressed
from fireside_kernel.ids import new_import_id, new_import_item_id
from fireside_kernel.text import normalize_name
from fireside_kernel.triple import Triple
from fireside_world.application import entities as ent_app
from fireside_world.application import facts as fact_app
from fireside_world.application.queries import effective_facts_query
from fireside_world.domain.model import Entity, Fact, FactDraft, Knowledge, Provenance
from fireside_world.domain.predicates import DEFAULT_REGISTRY

from fireside_import.domain.job import (
    ImportItem,
    ImportJob,
    ImportKind,
    ImportMode,
    ImportSource,
    ItemConflict,
    PolicySnapshot,
    ProposedEntity,
    ProposedFact,
)
from fireside_import.domain.normalize import entity_dedupe_key, fact_dedupe_key

logger = logging.getLogger(__name__)

PROFILE_KEYS = ("persona", "voice", "motivation", "initial_beliefs", "play_notes", "sheet")


def new_job(
    uow: Any,
    *,
    kind: ImportKind,
    mode: ImportMode,
    filename: str,
    data: bytes,
    mime: str,
    world_id: str | None = None,
    allow_pdf: bool = False,
    title: str | None = None,
) -> ImportJob:
    now = uow.clock.now()
    job = ImportJob(
        id=new_import_id(),
        kind=kind,
        mode=mode,
        source=ImportSource(
            filename=filename, mime=mime, size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest()
        ),
        world_id=world_id,
        title=title,
        policy_snapshot=PolicySnapshot(allow_pdf=allow_pdf),
        created_at=now,
        updated_at=now,
    )
    logger.info("import job created id=%s kind=%s mode=%s file=%s bytes=%d", job.id, kind, mode, filename, len(data))
    return job


def get_job(uow: Any, job_id: str) -> ImportJob:
    job = uow.imports.get_job(job_id)
    if job is None:
        raise NotFound("import", job_id)
    return job


def make_item(
    job: ImportJob,
    now: Any,
    *,
    entity: ProposedEntity | None = None,
    fact: ProposedFact | None = None,
    status: str = "proposed",
    reason: str | None = None,
    conflict: ItemConflict | None = None,
    created_ref: str | None = None,
    chunk_index: int | None = None,
    source_excerpt: str | None = None,
) -> ImportItem:
    if entity is not None:
        key = entity_dedupe_key(entity.kind, entity.name)
        kind = "entity"
    else:
        assert fact is not None
        key = fact_dedupe_key(fact.statement)
        kind = "fact"
    return ImportItem(
        id=new_import_item_id(),
        job_id=job.id,
        kind=kind,
        entity=entity,
        fact=fact,  # type: ignore[arg-type]
        chunk_index=chunk_index,
        source_excerpt=source_excerpt,
        dedupe_key=key,
        status=status,  # type: ignore[arg-type]
        reason=reason,
        conflict=conflict,
        created_ref=created_ref,
        created_at=now,  # type: ignore[arg-type]
    )


def progress(uow: Any, job: ImportJob, stage: str) -> None:
    uow.collect(
        ImportProgressed(
            import_id=job.id,
            world_id=job.world_id,
            done=job.stats.chunks_done + job.stats.chunks_failed,
            total=job.stats.chunks_total,
            stage=stage,
        )
    )


# ====================================================================== 实体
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


def create_entity_from(uow: Any, world_id: str, p: ProposedEntity) -> Entity:
    profile = {k: v for k, v in (p.profile or {}).items() if k in PROFILE_KEYS} if p.kind == "character" else None
    if profile is not None and "initial_beliefs" in profile:
        profile["initial_beliefs"] = list(profile["initial_beliefs"] or [])
    name = p.name
    for attempt in range(5):
        try:
            e = ent_app.create_entity(
                uow,
                world_id,
                kind=p.kind,
                name=name,
                aliases=list(p.aliases),  # type: ignore[arg-type]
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
    if p.status == "archived":
        e = ent_app.archive_entity(uow, e.id)
    return e


# ====================================================================== 设定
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
    if sb.object_name:
        obj: Any = names.resolve(sb.object_name)
        if obj is None:
            spec = DEFAULT_REGISTRY.get(sb.predicate)
            if spec is not None and spec.object_kind == "entity":
                logger.info("structured object %r unresolved; fact kept without triple", sb.object_name)
                return None
            obj = {"literal": sb.object_name}
    elif sb.literal is not None:
        obj = {"literal": sb.literal}
    else:
        return None
    return Triple(subject=subj, predicate=sb.predicate, object=obj, qualifier=sb.qualifier)


def write_fact(
    uow: Any,
    job: ImportJob,
    world_id: str,
    p: ProposedFact,
    *,
    structured: Triple | None,
    known_by: Sequence[str] = (),
) -> Fact:
    """layer 由提案给出（规则书 / 模组固定 world）；provenance 固定 import + importer（INV-5，零判断）。"""
    scope = p.scope if p.scope in ("common", "secret") else "common"
    known = tuple(dict.fromkeys(k for k in known_by if k)) if scope == "secret" else ()
    draft = FactDraft(
        world_id=world_id,
        layer=p.layer,
        channel_id=p.channel_id if p.layer == "channel" else None,  # type: ignore[arg-type]
        born_act_id=p.born_act_id if p.layer == "channel" else None,
        statement=p.statement,
        structured=structured,
        knowledge=Knowledge(scope=scope, known_by=known),
        presentation=p.presentation,  # type: ignore[arg-type]
        tags=tuple(p.tags),
        provenance=import_provenance(job, p.source_id),
    )
    try:
        return fact_app.create_fact(uow, draft)
    except ValidationError as exc:
        if structured is None and not known:
            raise
        logger.warning(
            "fact %r failed validation (%s); retrying without triple / unknown knowers", p.statement, exc.message
        )
        valid_known = tuple(k for k in known if ent_app.is_active_character(uow, world_id, k))
        return fact_app.create_fact(
            uow, replace(draft, structured=None, knowledge=Knowledge(scope=scope, known_by=valid_known))
        )


def structural_conflict(world_facts: Sequence[Fact], t: Triple | None) -> Fact | None:
    """单值谓词：同 (subject, predicate) 的生效世界层 fact 且宾语不同 → 冲突（零模型，03 §10）。"""
    if t is None or not DEFAULT_REGISTRY.is_single_valued(t.predicate):
        return None
    for f in world_facts:
        s = f.structured
        if s and s.subject == t.subject and s.predicate == t.predicate and s.object_key() != t.object_key():
            return f
    return None


def effective_world_facts(uow: Any, world_id: str) -> list[Fact]:
    return [f for f in effective_facts_query(uow, world_id, None, None) if f.layer == "world"]


def duplicate_of(uow: Any, world_id: str, p: ProposedFact) -> Fact | None:
    if p.source_id:
        f = uow.facts.by_import_source_id(world_id, p.source_id)
        if f is not None:
            return f
    return uow.facts.by_statement_hash(world_id, fact_dedupe_key(p.statement))


def remap_triple(d: Mapping[str, Any] | None, remap: Mapping[str, str]) -> Triple | None:
    if not d:
        return None
    subj = remap.get(d.get("subject", ""))
    if subj is None:
        logger.warning("triple subject %s not in document entities; triple dropped", d.get("subject"))
        return None
    obj = d.get("object")
    if isinstance(obj, str):
        if obj not in remap:
            logger.warning("triple object %s not in document entities; triple dropped", obj)
            return None
        obj = remap[obj]
    elif not (isinstance(obj, dict) and isinstance(obj.get("literal"), str)):
        return None
    return Triple(subject=subj, predicate=str(d.get("predicate")), object=obj, qualifier=d.get("qualifier"))
