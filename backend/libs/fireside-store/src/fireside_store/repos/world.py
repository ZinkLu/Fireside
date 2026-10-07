"""world 上下文仓储（ORM）：worlds / entities + character_profiles / facts + fact_knowledge / fact_terminations /
fact_references。返回领域对象（``fireside_world.domain.model``），不泄露实体。"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence

from fireside_kernel.errors import NotFound
from fireside_kernel.ids import ActId, ChannelId, EntityId, EventId, FactId, WorldId
from fireside_kernel.text import statement_hash
from fireside_world.domain.model import (
    CharacterProfile,
    Entity,
    EntityKind,
    Fact,
    FactTermination,
    Knowledge,
    Layer,
    Presentation,
    World,
    WorldStats,
)
from sqlalchemy import Select, delete, func, literal_column, select, table, text, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from fireside_store.entities.channel import ChannelEntity
from fireside_store.entities.settings import SampleInstallEntity
from fireside_store.entities.world import (
    CharacterProfileEntity,
    EntityEntity,
    FactEntity,
    FactKnowledgeEntity,
    FactReferenceEntity,
    FactTerminationEntity,
    PurgeWorldEntity,
    WorldEntity,
)
from fireside_store.orm.repository import BaseEntityRepository

logger = logging.getLogger(__name__)

#: 一次 IN (...) 的上限（SQLite 变量数限制）
CHUNK = 500


def _chunks(items: Sequence[str], n: int = CHUNK) -> Iterable[list[str]]:
    for i in range(0, len(items), n):
        yield list(items[i : i + n])


# ---------------------------------------------------------------- worlds
class SqlWorldRepository(BaseEntityRepository[WorldEntity]):
    async def get(self, world_id: WorldId) -> World | None:
        e = await self._get_entity(world_id)
        return e.to_domain() if e else None

    async def add(self, world: World) -> None:
        await self._add_entity(WorldEntity.from_domain(world))

    async def save(self, world: World) -> None:
        await self._execute(
            update(WorldEntity)
            .where(WorldEntity.id == world.id)
            .values(
                name=world.name,
                description=world.description,
                license_note=world.license_note,
                origin_kind=world.origin.kind,
                origin_source_ref=world.origin.source_ref,
                updated_at=world.updated_at,
            )
        )

    async def list(self) -> list[World]:
        rows = await self._execute(select(WorldEntity).order_by(WorldEntity.created_at.desc(), WorldEntity.id.desc()))
        return [e.to_domain() for e in rows.scalars()]

    async def stats(self, world_id: WorldId) -> WorldStats:
        characters = (
            select(func.count())
            .select_from(EntityEntity)
            .where(EntityEntity.world_id == world_id, EntityEntity.kind == "character", EntityEntity.status == "active")
            .scalar_subquery()
        )
        entities = (
            select(func.count())
            .select_from(EntityEntity)
            .where(EntityEntity.world_id == world_id, EntityEntity.status == "active")
            .scalar_subquery()
        )
        facts = (
            select(func.count())
            .select_from(FactEntity)
            .where(FactEntity.world_id == world_id, FactEntity.layer == "world")
            .scalar_subquery()
        )
        channels = (
            select(func.count())
            .select_from(ChannelEntity)
            .where(ChannelEntity.world_id == world_id, ChannelEntity.status != "archived")
            .scalar_subquery()
        )
        row = (await self._execute(select(characters, entities, facts, channels))).one()
        return WorldStats(characters=row[0], entities=row[1], facts=row[2], channels=row[3])

    async def delete(self, world_id: WorldId) -> None:
        """级联删除世界与其设定（放行不可变触发器：登记 ``_purge_worlds``）。"""
        await self._execute(sqlite_insert(PurgeWorldEntity).values(world_id=world_id).on_conflict_do_nothing())
        try:
            fact_ids = list(
                (await self._execute(select(FactEntity.id).where(FactEntity.world_id == world_id))).scalars()
            )
            for chunk in _chunks(fact_ids):
                await self._execute(delete(FactReferenceEntity).where(FactReferenceEntity.fact_id.in_(chunk)))
                await self._execute(delete(FactTerminationEntity).where(FactTerminationEntity.fact_id.in_(chunk)))
            await self._execute(delete(FactEntity).where(FactEntity.world_id == world_id))
            await self._execute(delete(SampleInstallEntity).where(SampleInstallEntity.world_id == world_id))
            await self._execute(delete(WorldEntity).where(WorldEntity.id == world_id))
        finally:
            await self._execute(delete(PurgeWorldEntity).where(PurgeWorldEntity.world_id == world_id))
        logger.info("world %s purged (%d facts)", world_id, len(fact_ids))


# ---------------------------------------------------------------- entities（含角色档案）
class SqlEntityRepository(BaseEntityRepository[EntityEntity]):
    # 外连接：SQLAlchemy 的类型不表达 NULL，右侧列在行里实际可能是 None（to_domain 接受 None）。
    def _select(self) -> Select[EntityEntity, CharacterProfileEntity]:
        return select(EntityEntity, CharacterProfileEntity).outerjoin(
            CharacterProfileEntity, CharacterProfileEntity.entity_id == EntityEntity.id
        )

    async def get(self, entity_id: EntityId) -> Entity | None:
        row = (await self._execute(self._select().where(EntityEntity.id == entity_id))).first()
        return row[0].to_domain(row[1]) if row is not None else None

    async def get_profile(self, entity_id: EntityId) -> CharacterProfile | None:
        e = await self.get(entity_id)
        return e.profile if e else None

    async def by_ids(self, ids: Iterable[EntityId]) -> list[Entity]:
        out: list[Entity] = []
        for chunk in _chunks(list(dict.fromkeys(ids))):
            rows = await self._execute(self._select().where(EntityEntity.id.in_(chunk)))
            out += [e.to_domain(p) for e, p in rows]
        return out

    async def add(self, entity: Entity) -> None:
        await self._add_entity(EntityEntity.from_domain(entity))
        if entity.profile is not None:
            await self._upsert_profile(entity.profile, entity)

    async def _upsert_profile(self, p: CharacterProfile, e: Entity) -> None:
        values = self._columns(
            CharacterProfileEntity,
            persona=p.persona,
            voice=p.voice,
            motivation=p.motivation,
            initial_beliefs=tuple(p.initial_beliefs),
            play_notes=p.play_notes,
            sheet=dict(p.sheet) if p.sheet is not None else None,
            updated_at=e.updated_at,
        )
        stmt = sqlite_insert(CharacterProfileEntity).values(entity_id=e.id, **values)
        await self._execute(stmt.on_conflict_do_update(index_elements=["entity_id"], set_=values))

    async def save(self, entity: Entity) -> None:
        await self._execute(
            update(EntityEntity)
            .where(EntityEntity.id == entity.id)
            .values(
                name=entity.name,
                aliases=tuple(entity.aliases),
                summary=entity.summary,
                attributes=dict(entity.attributes),
                avatar_ref=entity.avatar_ref,
                status=entity.status,
                updated_at=entity.updated_at,
            )
        )
        if entity.profile is not None:
            await self._upsert_profile(entity.profile, entity)

    async def list(
        self, world_id: WorldId, *, kind: EntityKind | None = None, include_archived: bool = False
    ) -> list[Entity]:
        stmt = self._select().where(EntityEntity.world_id == world_id)
        if kind:
            stmt = stmt.where(EntityEntity.kind == kind)
        if not include_archived:
            stmt = stmt.where(EntityEntity.status == "active")
        rows = await self._execute(stmt.order_by(EntityEntity.created_at, EntityEntity.id))
        return [e.to_domain(p) for e, p in rows]


# ---------------------------------------------------------------- facts
FACTS_FTS = table("facts_fts")


class SqlFactRepository(BaseEntityRepository[FactEntity]):
    async def _hydrate(self, entities: Sequence[FactEntity]) -> list[Fact]:
        """补上知晓者（fact_knowledge）再转成领域对象。"""
        if not entities:
            return []
        known: dict[FactId, list[EntityId]] = {e.id: [] for e in entities}
        for chunk in _chunks([e.id for e in entities]):
            rows = await self._execute(
                select(FactKnowledgeEntity.fact_id, FactKnowledgeEntity.entity_id).where(
                    FactKnowledgeEntity.fact_id.in_(chunk)
                )
            )
            for fact_id, entity_id in rows:
                known[fact_id].append(entity_id)
        return [e.to_domain(tuple(known[e.id])) for e in entities]

    async def _many(self, stmt: Select[FactEntity]) -> list[Fact]:
        return await self._hydrate(list((await self._execute(stmt)).scalars()))

    async def get(self, fact_id: FactId) -> Fact | None:
        out = await self._many(select(FactEntity).where(FactEntity.id == fact_id))
        return out[0] if out else None

    async def add(self, fact: Fact) -> None:
        await self._add_entity(FactEntity.from_domain(fact, statement_hash=statement_hash(fact.statement)))
        await self._insert_known(fact.id, fact.knowledge.known_by)

    async def _insert_known(self, fact_id: FactId, known_by: Sequence[EntityId]) -> None:
        for eid in dict.fromkeys(known_by):
            await self._execute(
                sqlite_insert(FactKnowledgeEntity).values(fact_id=fact_id, entity_id=eid).on_conflict_do_nothing()
            )

    async def patch_metadata(
        self,
        fact_id: FactId,
        *,
        knowledge: Knowledge | None = None,
        presentation: Presentation | None = None,
        tags: Sequence[str] | None = None,
    ) -> Fact:
        if knowledge is not None:
            await self._execute(
                update(FactEntity).where(FactEntity.id == fact_id).values(knowledge_scope=knowledge.scope)
            )
            await self._execute(delete(FactKnowledgeEntity).where(FactKnowledgeEntity.fact_id == fact_id))
            await self._insert_known(fact_id, knowledge.known_by)
        if presentation is not None:
            await self._execute(update(FactEntity).where(FactEntity.id == fact_id).values(presentation=presentation))
        if tags is not None:
            await self._execute(update(FactEntity).where(FactEntity.id == fact_id).values(tags=tuple(tags)))
        f = await self.get(fact_id)
        if f is None:
            raise NotFound("fact", fact_id)
        return f

    async def by_world(
        self, world_id: WorldId, *, layer: Layer | None = None, channel_id: ChannelId | None = None
    ) -> list[Fact]:
        stmt = select(FactEntity).where(FactEntity.world_id == world_id)
        if layer:
            stmt = stmt.where(FactEntity.layer == layer)
        if channel_id:
            stmt = stmt.where(FactEntity.channel_id == channel_id)
        return await self._many(stmt.order_by(FactEntity.created_at, FactEntity.id))

    async def by_ids(self, ids: Iterable[FactId]) -> list[Fact]:
        entities: list[FactEntity] = []
        for chunk in _chunks(list(dict.fromkeys(ids))):
            entities += (await self._execute(select(FactEntity).where(FactEntity.id.in_(chunk)))).scalars()
        return await self._hydrate(entities)

    async def revision_chain(self, fact_id: FactId) -> list[Fact]:
        """沿 ``revision_of`` 双向展开，按时间排序。"""
        seen: dict[FactId, Fact] = {}
        frontier = [fact_id]
        while frontier:
            fid = frontier.pop()
            if fid in seen:
                continue
            f = await self.get(fid)
            if f is None:
                continue
            seen[fid] = f
            if f.revision_of:
                frontier.append(f.revision_of)
            frontier += list(
                (await self._execute(select(FactEntity.id).where(FactEntity.revision_of == fid))).scalars()
            )
        return sorted(seen.values(), key=lambda f: (f.created_at, f.id))

    async def search(self, world_id: WorldId, q: str, *, limit: int = 50) -> list[Fact]:
        q = q.strip()
        if not q:
            return []
        if len(q) >= 3:  # FTS5 trigram：三个字符起
            stmt = (
                select(FactEntity)
                .join(FACTS_FTS, literal_column("facts_fts.rowid") == literal_column("facts.rowid"))
                .where(text("facts_fts MATCH :q").bindparams(q='"' + q.replace('"', '""') + '"'))
                .where(FactEntity.world_id == world_id)
                .limit(limit)
            )
        else:  # 短查询退化为 LIKE
            stmt = (
                select(FactEntity)
                .where(FactEntity.world_id == world_id, FactEntity.statement.contains(q, autoescape=True))
                .limit(limit)
            )
        return await self._many(stmt)

    async def by_import_source_id(self, world_id: WorldId, source_id: str) -> Fact | None:
        out = await self._many(
            select(FactEntity)
            .where(FactEntity.world_id == world_id, FactEntity.prov_import_source_id == source_id)
            .limit(1)
        )
        return out[0] if out else None

    async def by_statement_hash(self, world_id: WorldId, statement_hash: str) -> Fact | None:
        out = await self._many(
            select(FactEntity)
            .where(FactEntity.world_id == world_id, FactEntity.statement_hash == statement_hash)
            .limit(1)
        )
        return out[0] if out else None

    async def born_in(self, act_ids: Sequence[ActId]) -> list[Fact]:
        if not act_ids:
            return []
        entities: list[FactEntity] = []
        for chunk in _chunks(list(act_ids)):
            entities += (await self._execute(select(FactEntity).where(FactEntity.born_act_id.in_(chunk)))).scalars()
        return await self._hydrate(entities)

    async def delete_born_in_draft(self, act_id: ActId) -> list[FactId]:
        ids = list((await self._execute(select(FactEntity.id).where(FactEntity.born_act_id == act_id))).scalars())
        for chunk in _chunks(ids):
            await self._execute(delete(FactReferenceEntity).where(FactReferenceEntity.fact_id.in_(chunk)))
            await self._execute(delete(FactTerminationEntity).where(FactTerminationEntity.fact_id.in_(chunk)))
        await self._execute(delete(FactEntity).where(FactEntity.born_act_id == act_id))
        if ids:
            logger.info("deleted %d fact(s) born in draft %s", len(ids), act_id)
        return ids


# ---------------------------------------------------------------- fact_terminations
class SqlTerminationRepository(BaseEntityRepository[FactTerminationEntity]):
    async def add(self, t: FactTermination) -> None:
        await self._add_entity(FactTerminationEntity.from_domain(t))

    async def for_facts(self, fact_ids: Iterable[FactId]) -> list[FactTermination]:
        out: list[FactTermination] = []
        for chunk in _chunks(list(dict.fromkeys(fact_ids))):
            rows = await self._execute(
                select(FactTerminationEntity)
                .where(FactTerminationEntity.fact_id.in_(chunk))
                .order_by(FactTerminationEntity.id)
            )
            out += [t.to_domain() for t in rows.scalars()]
        return out

    async def for_world(self, world_id: WorldId) -> list[FactTermination]:
        rows = await self._execute(
            select(FactTerminationEntity)
            .join(FactEntity, FactEntity.id == FactTerminationEntity.fact_id)
            .where(FactEntity.world_id == world_id)
            .order_by(FactTerminationEntity.id)
        )
        return [t.to_domain() for t in rows.scalars()]

    async def at_act(self, act_id: ActId) -> list[FactTermination]:
        rows = await self._execute(select(FactTerminationEntity).where(FactTerminationEntity.act_id == act_id))
        return [t.to_domain() for t in rows.scalars()]

    async def delete_for_draft(self, act_id: ActId) -> None:
        await self._execute(delete(FactTerminationEntity).where(FactTerminationEntity.act_id == act_id))


# ---------------------------------------------------------------- fact_references
class SqlFactReferenceRepository(BaseEntityRepository[FactReferenceEntity]):
    async def add(self, fact_id: FactId, act_id: ActId, source: str, event_id: EventId | None = None) -> None:
        await self._execute(
            sqlite_insert(FactReferenceEntity)
            .values(fact_id=fact_id, act_id=act_id, source=source, event_id=event_id)
            .on_conflict_do_nothing()
        )

    async def invoked_in(self, act_ids: Sequence[ActId]) -> Mapping[ActId, frozenset[FactId]]:
        out: dict[ActId, set[FactId]] = {a: set() for a in act_ids}
        for chunk in _chunks(list(act_ids)):
            rows = await self._execute(
                select(FactReferenceEntity.fact_id, FactReferenceEntity.act_id).where(
                    FactReferenceEntity.act_id.in_(chunk)
                )
            )
            for fact_id, act_id in rows:
                out.setdefault(act_id, set()).add(fact_id)
        return {k: frozenset(v) for k, v in out.items()}

    async def act_ids_for_fact(self, fact_id: FactId) -> list[ActId]:
        """这条设定在哪些幕里被引用过（设定详情页的"出现在"）。"""
        rows = await self._execute(select(FactReferenceEntity.act_id).where(FactReferenceEntity.fact_id == fact_id))
        return list(dict.fromkeys(rows.scalars()))

    async def delete_for_act(self, act_id: ActId) -> None:
        await self._execute(delete(FactReferenceEntity).where(FactReferenceEntity.act_id == act_id))


__all__ = [
    "SqlEntityRepository",
    "SqlFactReferenceRepository",
    "SqlFactRepository",
    "SqlTerminationRepository",
    "SqlWorldRepository",
]
