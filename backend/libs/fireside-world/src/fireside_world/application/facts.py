"""设定写入原语与作者操作（03-world.md §4.6）。fact 不可变；"不再作数"用终止记录表达。"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.events import EventCollector, FactCreated, FactTerminated
from fireside_kernel.ids import ActId, FactId, WorldId, new_fact_id, new_termination_id
from fireside_kernel.triple import Triple, validate_triple_shape

from fireside_world.domain.model import (
    Fact,
    FactDraft,
    FactTermination,
    Knowledge,
    Presentation,
    Provenance,
    TerminationCause,
    default_presentation,
)
from fireside_world.domain.ports import (
    EntityRepository,
    FactRepository,
    TerminationRepository,
    WorldRepository,
)
from fireside_world.domain.predicates import DEFAULT_REGISTRY, PredicateRegistry

logger = logging.getLogger(__name__)


def _check_provenance(d: FactDraft) -> None:
    p = d.provenance
    if p.kind == "revision" and not d.revision_of:
        raise ValidationError("修订必须指向旧版本")
    if p.kind in ("picked", "promoted") and not p.source_fact_id:
        raise ValidationError("采纳到正传 / 加入世界设定必须记录来源设定")
    if p.kind == "adopted" and not p.source_candidate_id:
        raise ValidationError("采纳必须记录来源候选")


class FactService(BaseService):
    """设定写入原语与作者操作。"""

    clock: Clock
    entities: EntityRepository
    facts: FactRepository
    terminations: TerminationRepository
    worlds: WorldRepository
    collector: EventCollector

    async def get_fact(self, fact_id: FactId) -> Fact:
        f = await self.facts.get(fact_id)
        if f is None:
            raise NotFound("fact", fact_id)
        return f

    async def _validate_knowledge(self, world_id: WorldId, k: Knowledge) -> Knowledge:
        if k.scope == "common":
            if k.known_by:
                raise ValidationError("公共知识不需要列出知晓者", {"known_by": list(k.known_by)})
            return k
        known = tuple(dict.fromkeys(k.known_by))
        for eid in known:
            e = await self.entities.get(eid)
            if e is None or e.world_id != world_id or e.kind != "character":
                raise ValidationError("知晓者必须是本世界的人物", {"entity_id": eid})
        return replace(k, known_by=known)

    async def _validate_structured(self, d: FactDraft, registry: PredicateRegistry) -> None:
        """三元组形状、谓词注册表、引用实体须在本世界。"""
        if d.structured is None:
            return
        validate_triple_shape(d.structured)
        registry.validate(d.structured)
        for eid in (d.structured.subject, d.structured.object_entity):
            if eid:
                e = await self.entities.get(eid)
                if e is None or e.world_id != d.world_id:
                    raise ValidationError("三元组引用的实体不在本世界", {"entity_id": eid})

    async def validate_fact_draft(self, d: FactDraft, registry: PredicateRegistry = DEFAULT_REGISTRY) -> FactDraft:
        """§2.2 六条构造约束。"""
        if not d.statement.strip():
            raise ValidationError("设定语句不能为空")
        if d.layer == "channel" and (not d.channel_id or not d.born_act_id):
            raise ValidationError("只属于这次的设定必须有剧本与出生幕", {"layer": d.layer})
        if d.layer == "world" and d.channel_id:
            raise ValidationError("属于世界的设定不能挂在剧本上", {"channel_id": d.channel_id})
        await self._validate_structured(d, registry)
        knowledge = await self._validate_knowledge(d.world_id, d.knowledge)
        _check_provenance(d)
        return replace(d, knowledge=knowledge, statement=d.statement.strip())

    async def create_fact(self, draft: FactDraft, registry: PredicateRegistry = DEFAULT_REGISTRY) -> Fact:
        """写入原语（供 curation / import）。"""
        d = await self.validate_fact_draft(draft, registry)
        f = Fact(
            id=new_fact_id(),
            world_id=d.world_id,
            layer=d.layer,
            channel_id=d.channel_id,
            born_act_id=d.born_act_id,
            statement=d.statement,
            structured=d.structured,
            knowledge=d.knowledge,
            presentation=d.presentation or default_presentation(d.knowledge),
            provenance=d.provenance,
            revision_of=d.revision_of,
            tags=tuple(d.tags),
            created_at=self.clock.now(),
        )
        await self.facts.add(f)
        self.collector.collect(
            FactCreated(
                world_id=f.world_id,
                fact_id=f.id,
                layer=f.layer,
                channel_id=f.channel_id,
                knowledge_scope=f.knowledge.scope,
                known_by=f.knowledge.known_by,
            )
        )
        logger.info(
            "fact created id=%s world=%s layer=%s prov=%s born=%s",
            f.id,
            f.world_id,
            f.layer,
            f.provenance.kind,
            f.born_act_id,
        )
        return f

    async def create_handwritten_fact(
        self,
        world_id: WorldId,
        *,
        statement: str,
        structured: Triple | None = None,
        knowledge: Knowledge | None = None,
        presentation: Presentation | None = None,
        tags: Sequence[str] = (),
        registry: PredicateRegistry = DEFAULT_REGISTRY,
    ) -> Fact:
        if await self.worlds.get(world_id) is None:
            raise NotFound("world", world_id)
        return await self.create_fact(
            FactDraft(
                world_id=world_id,
                layer="world",
                statement=statement,
                structured=structured,
                knowledge=knowledge or Knowledge(),
                presentation=presentation,
                tags=tuple(tags),
                provenance=Provenance(kind="handwritten", author_role="driver"),
            ),
            registry,
        )

    async def terminate_fact(
        self,
        fact_id: FactId,
        *,
        act_id: ActId | None,
        cause: TerminationCause,
        cause_ref: str | None = None,
        note: str | None = None,
    ) -> FactTermination:
        f = await self.get_fact(fact_id)
        if cause in ("event", "resolution") and act_id is None:
            raise ValidationError("演出导致或裁决导致的终止必须落在某一幕")
        t = FactTermination(
            id=new_termination_id(),
            fact_id=fact_id,
            act_id=act_id,
            cause=cause,
            cause_ref=cause_ref,
            note=note,
            created_at=self.clock.now(),
        )
        await self.terminations.add(t)
        self.collector.collect(
            FactTerminated(
                world_id=f.world_id,
                fact_id=f.id,
                termination_id=t.id,
                channel_id=f.channel_id,
                knowledge_scope=f.knowledge.scope,
                known_by=f.knowledge.known_by,
            )
        )
        logger.info("fact terminated fact=%s cause=%s act=%s", fact_id, cause, act_id)
        return t

    async def revise_fact(
        self,
        fact_id: FactId,
        *,
        statement: str,
        structured: Triple | None = None,
        at_draft_act: ActId | None = None,
        registry: PredicateRegistry = DEFAULT_REGISTRY,
    ) -> Fact:
        old = await self.get_fact(fact_id)
        if any(t.cause == "revision" for t in await self.terminations.for_facts([old.id])):
            chain = await self.facts.revision_chain(old.id)
            raise ValidationError(
                "这条设定已经修订过，请修订最新版本", {"latest_fact_id": chain[-1].id if chain else None}
            )
        term_act = None if old.layer == "world" else at_draft_act
        new = await self.create_fact(
            FactDraft(
                world_id=old.world_id,
                layer=old.layer,
                channel_id=old.channel_id,
                born_act_id=(at_draft_act if old.layer == "channel" and at_draft_act else old.born_act_id),
                statement=statement,
                structured=structured if structured is not None else old.structured,
                knowledge=old.knowledge,
                presentation=old.presentation,
                tags=old.tags,
                provenance=Provenance(kind="revision", author_role="driver", source_fact_id=old.id),
                revision_of=old.id,
            ),
            registry,
        )
        await self.terminate_fact(old.id, act_id=term_act, cause="revision", cause_ref=new.id)
        logger.info("fact revised old=%s new=%s", old.id, new.id)
        return new

    async def retract_fact(self, fact_id: FactId, *, note: str | None = None) -> FactTermination:
        await self.get_fact(fact_id)
        for t in await self.terminations.for_facts([fact_id]):
            if t.act_id is None:
                logger.info("retract is idempotent fact=%s existing=%s", fact_id, t.id)
                return t
        return await self.terminate_fact(fact_id, act_id=None, cause="retract", note=note)

    async def patch_knowledge(
        self,
        fact_id: FactId,
        *,
        knowledge: Knowledge | None = None,
        presentation: Presentation | None = None,
        tags: Sequence[str] | None = None,
    ) -> Fact:
        f = await self.get_fact(fact_id)
        k = await self._validate_knowledge(f.world_id, knowledge) if knowledge is not None else None
        if k is not None and presentation is None and k.scope != f.knowledge.scope:
            presentation = default_presentation(k)
        out = await self.facts.patch_metadata(fact_id, knowledge=k, presentation=presentation, tags=tags)
        logger.info(
            "fact metadata patched id=%s scope=%s presentation=%s", fact_id, out.knowledge.scope, out.presentation
        )
        return out
