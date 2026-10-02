"""世界的增删改与 fork（03-world.md §3.2 / §4.7）。"""

from __future__ import annotations

import logging
from dataclasses import replace

from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.events import FactCreated
from fireside_kernel.ids import new_entity_id, new_fact_id, new_world_id
from fireside_kernel.triple import Triple

from fireside_world.domain.effective import module_facts
from fireside_world.domain.model import Origin, Provenance, World
from fireside_world.domain.ports import WorldRepos

logger = logging.getLogger(__name__)


async def get_world(repos: WorldRepos, world_id: str) -> World:
    w = await repos.worlds.get(world_id)
    if w is None:
        raise NotFound("world", world_id)
    return w


async def create_world(
    repos: WorldRepos,
    *,
    name: str,
    description: str = "",
    origin: Origin | None = None,
    license_note: str | None = None,
) -> World:
    if not name.strip():
        raise ValidationError("世界需要一个名字")
    now = repos.clock.now()
    w = World(
        id=new_world_id(),
        name=name.strip(),
        description=description,
        origin=origin or Origin(),
        license_note=license_note,
        created_at=now,
        updated_at=now,
    )
    await repos.worlds.add(w)
    logger.info("world created id=%s name=%r origin=%s", w.id, w.name, w.origin.kind)
    return w


async def update_world(
    repos: WorldRepos,
    world_id: str,
    *,
    name: str | None = None,
    description: str | None = None,
    license_note: str | None = None,
) -> World:
    w = await get_world(repos, world_id)
    if name is not None and not name.strip():
        raise ValidationError("世界需要一个名字")
    w = replace(
        w,
        name=name.strip() if name is not None else w.name,
        description=description if description is not None else w.description,
        license_note=license_note if license_note is not None else w.license_note,
        updated_at=repos.clock.now(),
    )
    await repos.worlds.save(w)
    logger.info("world updated id=%s", world_id)
    return w


async def delete_world(repos: WorldRepos, world_id: str) -> None:
    await get_world(repos, world_id)
    if await repos.channels.has_channels(world_id):
        raise PreconditionFailed(ErrorCode.E_WORLD_IN_USE, "这个世界还有剧本，先把剧本归档", {"world_id": world_id})
    await repos.worlds.delete(world_id)
    logger.info("world deleted id=%s", world_id)


async def fork_world(repos: WorldRepos, world_id: str, *, name: str) -> World:
    """复制实体（含档案）与模组出生值；不复制 channel、event、channel 层 fact 与终止（Q-019：上游更新不同步）。"""
    src = await get_world(repos, world_id)
    new = await create_world(
        repos,
        name=name or f"{src.name}（分支）",
        description=src.description,
        origin=Origin(kind="forked", source_ref=src.id),
        license_note=src.license_note,
    )
    remap: dict[str, str] = {}
    now = repos.clock.now()
    for e in await repos.entities.list(world_id, include_archived=True):
        nid = new_entity_id()
        remap[e.id] = nid
        profile = replace(e.profile, entity_id=nid) if e.profile else None
        await repos.entities.add(
            replace(e, id=nid, world_id=new.id, profile=profile, avatar_ref=None, created_at=now, updated_at=now)
        )
    facts = await repos.facts.by_world(world_id, layer="world")
    terms = await repos.terminations.for_facts([f.id for f in facts])
    for f in module_facts(facts, terms):
        structured = _remap_triple(f.structured, remap)
        known = tuple(remap[x] for x in f.knowledge.known_by if x in remap)
        g = replace(
            f,
            id=new_fact_id(),
            world_id=new.id,
            born_act_id=None,
            structured=structured,
            knowledge=replace(f.knowledge, known_by=known),
            revision_of=None,
            created_at=now,
            provenance=Provenance(kind="import", author_role="importer", source_fact_id=f.id, import_source_id=f.id),
        )
        await repos.facts.add(g)
        repos.collect(
            FactCreated(
                world_id=new.id,
                fact_id=g.id,
                layer=g.layer,
                channel_id=None,
                knowledge_scope=g.knowledge.scope,
                known_by=g.knowledge.known_by,
            )
        )
    logger.info("world forked src=%s new=%s entities=%d", world_id, new.id, len(remap))
    return new


def _remap_triple(t: Triple | None, remap: dict[str, str]) -> Triple | None:
    if t is None:
        return None
    if t.subject not in remap:
        return None
    obj = t.object
    if isinstance(obj, str):
        if obj not in remap:
            return None
        obj = remap[obj]
    return Triple(subject=remap[t.subject], predicate=t.predicate, object=obj, qualifier=t.qualifier)
