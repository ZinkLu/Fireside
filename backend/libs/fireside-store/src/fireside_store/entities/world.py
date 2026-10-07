"""world 表：worlds / entities / character_profiles / facts / fact_* / _purge_worlds。"""

from datetime import datetime
from typing import Any, Self

from fireside_kernel.ids import (
    ActId,
    CandidateId,
    ChannelId,
    EntityId,
    EventId,
    FactId,
    ImportId,
    TerminationId,
    WorldId,
)
from fireside_kernel.triple import Triple
from fireside_world.domain.model import (
    AuthorRole,
    CharacterProfile,
    Entity,
    EntityKind,
    EntityStatus,
    Fact,
    FactTermination,
    Knowledge,
    Layer,
    Origin,
    OriginKind,
    Presentation,
    Provenance,
    ProvenanceKind,
    Scope,
    TerminationCause,
    World,
)
from sqlalchemy import CheckConstraint, Computed, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from fireside_store.orm.base import Base
from fireside_store.orm.types import JsonOf


class WorldEntity(Base):
    __tablename__ = "worlds"
    __table_args__ = (CheckConstraint("origin_kind IN ('blank','sample','imported','forked')", name="origin_kind"),)

    id: Mapped[WorldId] = mapped_column(primary_key=True)
    name: Mapped[str]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    description: Mapped[str] = mapped_column(default="", server_default=text("''"))
    origin_kind: Mapped[OriginKind] = mapped_column(Text, default="blank", server_default=text("'blank'"))
    origin_source_ref: Mapped[str | None] = mapped_column(default=None)
    license_note: Mapped[str | None] = mapped_column(default=None)

    def to_domain(self) -> World:
        return World(
            id=self.id,
            name=self.name,
            description=self.description,
            origin=Origin(kind=self.origin_kind, source_ref=self.origin_source_ref),
            license_note=self.license_note,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    @classmethod
    def from_domain(cls, w: World) -> Self:
        return cls(
            id=w.id,
            name=w.name,
            created_at=w.created_at,
            updated_at=w.updated_at,
            description=w.description,
            origin_kind=w.origin.kind,
            origin_source_ref=w.origin.source_ref,
            license_note=w.license_note,
        )


class EntityEntity(Base):
    __tablename__ = "entities"
    __table_args__ = (
        CheckConstraint("kind IN ('character','place','item','faction','concept')", name="kind"),
        CheckConstraint("json_valid(aliases_json)", name="aliases_json"),
        CheckConstraint("json_valid(attributes_json)", name="attributes_json"),
        CheckConstraint("status IN ('active','archived')", name="status"),
        Index("idx_entities_world_kind", "world_id", "kind"),
        Index("idx_entities_world_name", "world_id", "name"),
    )

    id: Mapped[EntityId] = mapped_column(primary_key=True)
    world_id: Mapped[WorldId] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"))
    kind: Mapped[EntityKind] = mapped_column(Text)
    name: Mapped[str]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    aliases: Mapped[tuple[str, ...]] = mapped_column(
        "aliases_json", JsonOf(tuple[str, ...]), default=(), server_default=text("'[]'")
    )
    summary: Mapped[str] = mapped_column(default="", server_default=text("''"))
    attributes: Mapped[dict[str, Any]] = mapped_column(  # TODO(typed): 作者自由填写的实体属性（键值任意）
        "attributes_json", JsonOf(dict[str, Any]), default_factory=dict, server_default=text("'{}'")
    )
    avatar_ref: Mapped[str | None] = mapped_column(default=None)
    status: Mapped[EntityStatus] = mapped_column(Text, default="active", server_default=text("'active'"))

    def to_domain(self, profile: "CharacterProfileEntity | None" = None) -> Entity:
        return Entity(
            id=self.id,
            world_id=self.world_id,
            kind=self.kind,
            name=self.name,
            aliases=tuple(self.aliases),
            summary=self.summary,
            attributes=dict(self.attributes),
            avatar_ref=self.avatar_ref,
            status=self.status,
            profile=profile.to_domain() if profile is not None else None,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    @classmethod
    def from_domain(cls, e: Entity) -> Self:
        return cls(
            id=e.id,
            world_id=e.world_id,
            kind=e.kind,
            name=e.name,
            created_at=e.created_at,
            updated_at=e.updated_at,
            aliases=tuple(e.aliases),
            summary=e.summary,
            attributes=dict(e.attributes),
            avatar_ref=e.avatar_ref,
            status=e.status,
        )


class CharacterProfileEntity(Base):
    __tablename__ = "character_profiles"
    __table_args__ = (
        CheckConstraint("json_valid(initial_beliefs_json)", name="initial_beliefs_json"),
        CheckConstraint("sheet_json IS NULL OR json_valid(sheet_json)", name="sheet_json"),
    )

    entity_id: Mapped[EntityId] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), primary_key=True)
    updated_at: Mapped[datetime]
    persona: Mapped[str] = mapped_column(default="", server_default=text("''"))
    voice: Mapped[str] = mapped_column(default="", server_default=text("''"))
    motivation: Mapped[str] = mapped_column(default="", server_default=text("''"))
    initial_beliefs: Mapped[tuple[str, ...]] = mapped_column(
        "initial_beliefs_json", JsonOf(tuple[str, ...]), default=(), server_default=text("'[]'")
    )
    play_notes: Mapped[str] = mapped_column(default="", server_default=text("''"))
    sheet: Mapped[dict[str, Any] | None] = mapped_column(  # 角色卡：形状由规则引擎决定（开放结构）
        "sheet_json", JsonOf(dict[str, Any]), default=None
    )

    def to_domain(self) -> CharacterProfile:
        return CharacterProfile(
            entity_id=self.entity_id,
            persona=self.persona,
            voice=self.voice,
            motivation=self.motivation,
            initial_beliefs=tuple(self.initial_beliefs),
            play_notes=self.play_notes,
            sheet=dict(self.sheet) if self.sheet is not None else None,
        )

    @classmethod
    def from_domain(cls, p: CharacterProfile, *, updated_at: datetime) -> Self:
        return cls(
            entity_id=p.entity_id,
            updated_at=updated_at,
            persona=p.persona,
            voice=p.voice,
            motivation=p.motivation,
            initial_beliefs=tuple(p.initial_beliefs),
            play_notes=p.play_notes,
            sheet=dict(p.sheet) if p.sheet is not None else None,
        )


class FactEntity(Base):
    __tablename__ = "facts"
    __table_args__ = (
        CheckConstraint("layer IN ('world','channel')", name="layer"),
        CheckConstraint("structured_json IS NULL OR json_valid(structured_json)", name="structured_json"),
        CheckConstraint("knowledge_scope IN ('common','secret')", name="knowledge_scope"),
        CheckConstraint("presentation IN ('boxed','gm_notes')", name="presentation"),
        CheckConstraint(
            "prov_kind IN ('import','handwritten','driver','adopted','picked','promoted','revision')", name="prov_kind"
        ),
        CheckConstraint("prov_author_role IN ('driver','seat','system','importer')", name="prov_author_role"),
        CheckConstraint("json_valid(prov_source_event_ids_json)", name="prov_source_event_ids_json"),
        CheckConstraint("json_valid(tags_json)", name="tags_json"),
        CheckConstraint("layer = 'world' OR channel_id IS NOT NULL", name="channel_layer_has_channel"),
        CheckConstraint("layer = 'world' OR born_act_id IS NOT NULL", name="channel_layer_has_born_act"),
        CheckConstraint("layer = 'channel' OR channel_id IS NULL", name="world_layer_no_channel"),
        Index("idx_facts_world_layer", "world_id", "layer"),
        Index("idx_facts_channel_born", "channel_id", "born_act_id"),
        Index("idx_facts_subject_pred", "subject_id", "predicate"),
        Index("idx_facts_hash", "world_id", "statement_hash"),
        Index("idx_facts_revision_of", "revision_of"),
        Index("idx_facts_import_source", "world_id", "prov_import_source_id"),
        Index("idx_facts_born", "born_act_id"),
    )

    id: Mapped[FactId] = mapped_column(primary_key=True)
    world_id: Mapped[WorldId] = mapped_column(ForeignKey("worlds.id"))
    layer: Mapped[Layer] = mapped_column(Text)
    statement: Mapped[str]
    statement_hash: Mapped[str]
    knowledge_scope: Mapped[Scope] = mapped_column(Text)
    presentation: Mapped[Presentation] = mapped_column(Text)
    prov_kind: Mapped[ProvenanceKind] = mapped_column(Text)
    prov_author_role: Mapped[AuthorRole] = mapped_column(Text)
    created_at: Mapped[datetime]
    channel_id: Mapped[ChannelId | None] = mapped_column(default=None)
    born_act_id: Mapped[ActId | None] = mapped_column(default=None)
    structured: Mapped[Triple | None] = mapped_column("structured_json", JsonOf(Triple | None), default=None)
    # 生成列（VIRTUAL）：由 structured_json 派生，只读
    subject_id: Mapped[EntityId | None] = mapped_column(
        Computed("json_extract(structured_json, '$.subject')", persisted=False), init=False
    )
    predicate: Mapped[str | None] = mapped_column(
        Computed("json_extract(structured_json, '$.predicate')", persisted=False), init=False
    )
    object_id: Mapped[EntityId | None] = mapped_column(
        Computed(
            "CASE WHEN json_type(structured_json, '$.object') = 'text'"
            " THEN json_extract(structured_json, '$.object') END",
            persisted=False,
        ),
        init=False,
    )
    object_literal: Mapped[str | None] = mapped_column(
        Computed("json_extract(structured_json, '$.object.literal')", persisted=False), init=False
    )
    prov_source_event_ids: Mapped[tuple[EventId, ...]] = mapped_column(
        "prov_source_event_ids_json", JsonOf(tuple[str, ...]), default=(), server_default=text("'[]'")
    )
    prov_source_fact_id: Mapped[FactId | None] = mapped_column(default=None)
    prov_source_candidate_id: Mapped[CandidateId | None] = mapped_column(default=None)
    prov_import_job_id: Mapped[ImportId | None] = mapped_column(default=None)
    prov_import_source_id: Mapped[str | None] = mapped_column(default=None)
    revision_of: Mapped[FactId | None] = mapped_column(default=None)
    tags: Mapped[tuple[str, ...]] = mapped_column(
        "tags_json", JsonOf(tuple[str, ...]), default=(), server_default=text("'[]'")
    )

    def to_domain(self, known_by: tuple[EntityId, ...] = ()) -> Fact:
        return Fact(
            id=self.id,
            world_id=self.world_id,
            layer=self.layer,
            channel_id=self.channel_id,
            born_act_id=self.born_act_id,
            statement=self.statement,
            structured=self.structured,
            knowledge=Knowledge(scope=self.knowledge_scope, known_by=tuple(sorted(known_by))),
            presentation=self.presentation,
            provenance=Provenance(
                kind=self.prov_kind,
                author_role=self.prov_author_role,
                source_event_ids=tuple(self.prov_source_event_ids),
                source_fact_id=self.prov_source_fact_id,
                source_candidate_id=self.prov_source_candidate_id,
                import_job_id=self.prov_import_job_id,
                import_source_id=self.prov_import_source_id,
            ),
            revision_of=self.revision_of,
            tags=tuple(self.tags),
            created_at=self.created_at,
        )

    @classmethod
    def from_domain(cls, f: Fact, *, statement_hash: str) -> Self:
        p = f.provenance
        return cls(
            id=f.id,
            world_id=f.world_id,
            layer=f.layer,
            statement=f.statement,
            statement_hash=statement_hash,
            knowledge_scope=f.knowledge.scope,
            presentation=f.presentation,
            prov_kind=p.kind,
            prov_author_role=p.author_role,
            created_at=f.created_at,
            channel_id=f.channel_id,
            born_act_id=f.born_act_id,
            structured=f.structured,
            prov_source_event_ids=tuple(p.source_event_ids),
            prov_source_fact_id=p.source_fact_id,
            prov_source_candidate_id=p.source_candidate_id,
            prov_import_job_id=p.import_job_id,
            prov_import_source_id=p.import_source_id,
            revision_of=f.revision_of,
            tags=tuple(f.tags),
        )


class FactKnowledgeEntity(Base):
    __tablename__ = "fact_knowledge"
    __table_args__ = (Index("idx_fact_knowledge_entity", "entity_id"),)

    fact_id: Mapped[FactId] = mapped_column(ForeignKey("facts.id", ondelete="CASCADE"), primary_key=True)
    entity_id: Mapped[EntityId] = mapped_column(primary_key=True)


class FactTerminationEntity(Base):
    __tablename__ = "fact_terminations"
    __table_args__ = (
        CheckConstraint("cause IN ('event','resolution','revision','retract')", name="cause"),
        Index("idx_fact_terminations_fact", "fact_id"),
        Index("idx_fact_terminations_act", "act_id"),
    )

    id: Mapped[TerminationId] = mapped_column(primary_key=True)
    fact_id: Mapped[FactId] = mapped_column(ForeignKey("facts.id", ondelete="CASCADE"))
    cause: Mapped[TerminationCause] = mapped_column(Text)
    created_at: Mapped[datetime]
    act_id: Mapped[ActId | None] = mapped_column(default=None)
    cause_ref: Mapped[str | None] = mapped_column(default=None)
    note: Mapped[str | None] = mapped_column(default=None)

    def to_domain(self) -> FactTermination:
        return FactTermination(
            id=self.id,
            fact_id=self.fact_id,
            act_id=self.act_id,
            cause=self.cause,
            cause_ref=self.cause_ref,
            note=self.note,
            created_at=self.created_at,
        )

    @classmethod
    def from_domain(cls, t: FactTermination) -> Self:
        return cls(
            id=t.id,
            fact_id=t.fact_id,
            cause=t.cause,
            created_at=t.created_at,
            act_id=t.act_id,
            cause_ref=t.cause_ref,
            note=t.note,
        )


class FactReferenceEntity(Base):
    __tablename__ = "fact_references"
    __table_args__ = (
        CheckConstraint("source IN ('summary','mention')", name="source"),
        Index("idx_fact_references_act", "act_id"),
    )

    fact_id: Mapped[FactId] = mapped_column(primary_key=True)
    act_id: Mapped[ActId] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(primary_key=True)
    event_id: Mapped[EventId | None] = mapped_column(default=None)


class PurgeWorldEntity(Base):
    """删除世界时临时登记，放行 facts / fact_terminations 的删除触发器。"""

    __tablename__ = "_purge_worlds"

    world_id: Mapped[WorldId] = mapped_column(primary_key=True)


__all__ = [
    "CharacterProfileEntity",
    "EntityEntity",
    "FactEntity",
    "FactKnowledgeEntity",
    "FactReferenceEntity",
    "FactTerminationEntity",
    "PurgeWorldEntity",
    "WorldEntity",
]
