"""世界、实体、设定、关系图（30-contracts/01-rest-api.md §2 / §3）。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends, Response
from fireside_kernel.errors import NotFound, VisibilityDenied
from fireside_kernel.ids import ActId, BranchId, ChannelId, EntityId, FactId, WorldId
from fireside_kernel.triple import Triple
from fireside_store import SqlRepositories
from fireside_world.domain.model import Knowledge, ProfilePatch
from pydantic import BaseModel, ConfigDict, Field

from fireside_server.container import Container
from fireside_server.deps import (
    View,
    author_view,
    entity_service,
    fact_service,
    get_container,
    read,
    timeline_service,
    view_dep,
    world_query_service,
    world_service,
    write,
)
from fireside_server.dto import entity_dto, fact_dto, j

if TYPE_CHECKING:
    from fireside_timeline.application import TimelineService
    from fireside_world.application import EntityService, FactService, WorldQueryService, WorldService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["worlds"])
facts_router = APIRouter(tags=["facts"])


class WorldIn(BaseModel):
    name: str
    description: str = ""


class WorldPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    license_note: str | None = None


class ForkIn(BaseModel):
    name: str = ""


class ProfileIn(BaseModel):
    """角色档案的部分更新（缺省的字段不改；entity_id 等服务端字段忽略）。"""

    model_config = ConfigDict(extra="ignore")
    persona: str | None = None
    voice: str | None = None
    motivation: str | None = None
    initial_beliefs: list[str] | None = None
    play_notes: str | None = None
    sheet: dict[str, Any] | None = None  # 规则书角色卡：形状由规则引擎决定

    def to_patch(self) -> ProfilePatch:
        return ProfilePatch(
            persona=self.persona,
            voice=self.voice,
            motivation=self.motivation,
            initial_beliefs=tuple(self.initial_beliefs) if self.initial_beliefs is not None else None,
            play_notes=self.play_notes,
            sheet=self.sheet,
        )


class EntityIn(BaseModel):
    kind: Literal["character", "place", "item", "faction", "concept"]
    name: str
    aliases: list[str] = Field(default_factory=list)
    summary: str = ""
    attributes: dict[str, Any] = Field(default_factory=dict)
    profile: ProfileIn | None = None


class EntityPatch(BaseModel):
    name: str | None = None
    aliases: list[str] | None = None
    summary: str | None = None
    attributes: dict[str, Any] | None = None
    profile: ProfileIn | None = None
    avatar_ref: str | None = None
    clear_avatar: bool = False


class TripleIn(BaseModel):
    subject: EntityId
    predicate: str
    object: EntityId | dict[str, str]
    qualifier: str | None = None

    def to_triple(self) -> Triple:
        return Triple(subject=self.subject, predicate=self.predicate, object=self.object, qualifier=self.qualifier)


class KnowledgeIn(BaseModel):
    scope: Literal["common", "secret"] = "common"
    known_by: list[EntityId] = Field(default_factory=list)

    def to_knowledge(self) -> Knowledge:
        return Knowledge(scope=self.scope, known_by=tuple(self.known_by))


class FactIn(BaseModel):
    statement: str
    structured: TripleIn | None = None
    knowledge: KnowledgeIn | None = None
    presentation: Literal["boxed", "gm_notes"] | None = None
    tags: list[str] = Field(default_factory=list)


class ReviseIn(BaseModel):
    statement: str
    structured: TripleIn | None = None


class RetractIn(BaseModel):
    note: str | None = None


class KnowledgePatch(BaseModel):
    knowledge: KnowledgeIn | None = None
    presentation: Literal["boxed", "gm_notes"] | None = None
    tags: list[str] | None = None


# ------------------------------------------------------------------ 世界
@router.get("/worlds", operation_id="worlds_list")
async def list_worlds(c: Container = Depends(get_container), _: View = Depends(author_view)) -> list[dict[str, Any]]:
    async with read(c) as u:
        return [{**j(w), "stats": await u.worlds.stats(w.id)} for w in await u.worlds.list()]


@router.post("/worlds", status_code=201, operation_id="worlds_create")
async def create_world(
    body: WorldIn,
    c: Container = Depends(get_container),
    worlds: WorldService = Depends(world_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        w = await worlds.create_world(name=body.name, description=body.description)
    return j(w)


@router.get("/worlds/{world_id}", operation_id="worlds_get")
async def get_world(
    world_id: WorldId, c: Container = Depends(get_container), worlds: WorldService = Depends(world_service)
) -> dict[str, Any]:
    async with read(c) as u:
        w = await worlds.get_world(world_id)
        return {**j(w), "stats": await u.worlds.stats(w.id)}


@router.patch("/worlds/{world_id}", operation_id="worlds_update")
async def update_world(
    world_id: WorldId,
    body: WorldPatch,
    c: Container = Depends(get_container),
    worlds: WorldService = Depends(world_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        return j(await worlds.update_world(world_id, **body.model_dump(exclude_none=True)))


@router.delete("/worlds/{world_id}", status_code=204, operation_id="worlds_delete")
async def delete_world(
    world_id: WorldId,
    c: Container = Depends(get_container),
    worlds: WorldService = Depends(world_service),
    _: View = Depends(author_view),
) -> Response:
    async with write(c):
        await worlds.delete_world(world_id)
    return Response(status_code=204)


@router.post("/worlds/{world_id}/fork", status_code=201, operation_id="worlds_fork")
async def fork_world(
    world_id: WorldId,
    body: ForkIn,
    c: Container = Depends(get_container),
    worlds: WorldService = Depends(world_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        return j(await worlds.fork_world(world_id, name=body.name))


# ------------------------------------------------------------------ 实体
@router.get("/worlds/{world_id}/entities", operation_id="worlds_entities")
async def list_entities(
    world_id: WorldId,
    kind: str | None = None,
    q: str | None = None,
    include_archived: bool = False,
    c: Container = Depends(get_container),
    entities: EntityService = Depends(entity_service),
    view: View = Depends(view_dep),
) -> list[dict[str, Any]]:
    async with read(c):
        items = await entities.list_entities(world_id, kind=kind, q=q, include_archived=include_archived)  # type: ignore[arg-type]
    return [entity_dto(e, view_entity=view.entity_id, is_author=view.is_author) for e in items]


@router.post("/worlds/{world_id}/entities", status_code=201, operation_id="worlds_entities_create")
async def create_entity(
    world_id: WorldId,
    body: EntityIn,
    c: Container = Depends(get_container),
    entities: EntityService = Depends(entity_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        e = await entities.create_entity(
            world_id,
            kind=body.kind,
            name=body.name,
            aliases=body.aliases,
            summary=body.summary,
            attributes=body.attributes,
            profile=body.profile.to_patch() if body.profile is not None else None,
        )
    return entity_dto(e)


@router.get("/entities/{entity_id}", operation_id="entities_get")
async def get_entity(
    entity_id: EntityId,
    c: Container = Depends(get_container),
    entities: EntityService = Depends(entity_service),
    view: View = Depends(view_dep),
) -> dict[str, Any]:
    async with read(c):
        e = await entities.get_entity(entity_id)
    return entity_dto(e, view_entity=view.entity_id, is_author=view.is_author)


@router.patch("/entities/{entity_id}", operation_id="entities_update")
async def update_entity(
    entity_id: EntityId,
    body: EntityPatch,
    c: Container = Depends(get_container),
    entities: EntityService = Depends(entity_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        changes = body.model_dump(exclude_unset=True, exclude={"profile"})
        if body.profile is not None:
            changes["profile"] = body.profile.to_patch()
        e = await entities.update_entity(entity_id, **changes)
    return entity_dto(e)


@router.delete("/entities/{entity_id}", operation_id="entities_delete")
async def archive_entity(
    entity_id: EntityId,
    c: Container = Depends(get_container),
    entities: EntityService = Depends(entity_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        return entity_dto(await entities.archive_entity(entity_id))


# ------------------------------------------------------------------ 分支解析
async def _resolve_act(
    u: SqlRepositories, timeline: TimelineService, branch: BranchId | None, as_of_act: ActId | None
) -> tuple[ChannelId | None, ActId | None]:
    """返回 (channel_id, act_id)。``branch`` → 草稿 ?? tip。"""
    if as_of_act:
        a = await u.acts.get(as_of_act)
        if a is None:
            raise NotFound("act", as_of_act)
        return a.channel_id, a.id
    if branch:
        b = await timeline.get_branch(branch)
        return b.channel_id, b.draft_act_id or b.tip_act_id
    return None, None


# ------------------------------------------------------------------ 设定
@router.get("/worlds/{world_id}/facts", operation_id="facts_list")
async def list_facts(
    world_id: WorldId,
    layer: str | None = None,
    channel: ChannelId | None = None,
    branch: BranchId | None = None,
    as_of_act: ActId | None = None,
    effective: bool | None = None,
    q: str | None = None,
    c: Container = Depends(get_container),
    queries: WorldQueryService = Depends(world_query_service),
    timeline: TimelineService = Depends(timeline_service),
    view: View = Depends(view_dep),
) -> list[dict[str, Any]]:
    async with read(c) as u:
        ch_id, act_id = await _resolve_act(u, timeline, branch, as_of_act)
        ch_id = ch_id or channel
        items = await queries.facts_query(
            world_id, channel_id=ch_id, act_id=act_id, layer=layer, effective=effective, q=q
        )
    if not view.is_author:
        items = [x for x in items if x.effective and x.fact.knowledge.knows(view.entity_id)]
    return [
        fact_dto(
            x.fact,
            effective=x.effective,
            terminated_at_act=x.terminated_at_act,
            born_depth=x.born_depth,
            is_author=view.is_author,
        )
        for x in items
    ]


@router.post("/worlds/{world_id}/facts", status_code=201, operation_id="facts_create")
async def create_fact(
    world_id: WorldId,
    body: FactIn,
    c: Container = Depends(get_container),
    facts: FactService = Depends(fact_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        f = await facts.create_handwritten_fact(
            world_id,
            statement=body.statement,
            structured=body.structured.to_triple() if body.structured else None,
            knowledge=body.knowledge.to_knowledge() if body.knowledge else None,
            presentation=body.presentation,
            tags=body.tags,
            registry=c.registry,
        )
    return fact_dto(f)


@facts_router.get("/facts/{fact_id}", operation_id="facts_get")
async def get_fact(
    fact_id: FactId,
    c: Container = Depends(get_container),
    queries: WorldQueryService = Depends(world_query_service),
    view: View = Depends(view_dep),
) -> dict[str, Any]:
    async with read(c) as u:
        d = await queries.fact_detail(fact_id)
        ref_acts = await u.fact_refs.act_ids_for_fact(fact_id)
        depths = await u.acts.depth_of(ref_acts)
    if not view.is_author and not d.fact.knowledge.knows(view.entity_id):
        raise NotFound("fact", fact_id)
    out = fact_dto(d.fact, is_author=view.is_author)
    if view.is_author:
        out["terminations"] = j(d.terminations)
        out["revision_chain"] = j(d.revision_chain)
        out["references"] = {"count": len(ref_acts), "last_depth": max(depths.values(), default=None)}
    return out


@facts_router.post("/facts/{fact_id}/revise", status_code=201, operation_id="facts_revise")
async def revise_fact(
    fact_id: FactId,
    body: ReviseIn,
    at_draft_act: ActId | None = None,
    c: Container = Depends(get_container),
    facts: FactService = Depends(fact_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        f = await facts.revise_fact(
            fact_id,
            statement=body.statement,
            structured=body.structured.to_triple() if body.structured else None,
            at_draft_act=at_draft_act,
            registry=c.registry,
        )
    return fact_dto(f)


@facts_router.post("/facts/{fact_id}/retract", operation_id="facts_retract")
async def retract_fact(
    fact_id: FactId,
    body: RetractIn,
    c: Container = Depends(get_container),
    facts: FactService = Depends(fact_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        await facts.retract_fact(fact_id, note=body.note)
        return fact_dto(await facts.get_fact(fact_id))


@facts_router.patch("/facts/{fact_id}/knowledge", operation_id="facts_knowledge")
async def patch_knowledge(
    fact_id: FactId,
    body: KnowledgePatch,
    c: Container = Depends(get_container),
    facts: FactService = Depends(fact_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        f = await facts.patch_knowledge(
            fact_id,
            knowledge=body.knowledge.to_knowledge() if body.knowledge else None,
            presentation=body.presentation,
            tags=body.tags,
        )
    return fact_dto(f)


# ------------------------------------------------------------------ 关系图
@router.get("/worlds/{world_id}/graph", operation_id="worlds_graph")
async def graph(
    world_id: WorldId,
    branch: BranchId | None = None,
    as_of_act: ActId | None = None,
    c: Container = Depends(get_container),
    queries: WorldQueryService = Depends(world_query_service),
    timeline: TimelineService = Depends(timeline_service),
    view: View = Depends(view_dep),
) -> dict[str, Any]:
    async with read(c) as u:
        ch_id, act_id = await _resolve_act(u, timeline, branch, as_of_act)
        if not view.is_author and ch_id and view.channel_id and ch_id != view.channel_id:
            raise VisibilityDenied("这部剧本不在你的视角里")
        g = await queries.graph_query(
            world_id,
            channel_id=ch_id,
            act_id=act_id,
            as_entity=None if view.is_author else view.entity_id,
            as_seat=None if view.is_author else view.seat_id,
            registry=c.registry,
        )
    return j(g)
