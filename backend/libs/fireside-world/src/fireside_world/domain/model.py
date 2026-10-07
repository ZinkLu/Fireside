"""world 上下文实体（00-foundation/03-domain-model.md §3，10-backend/03-world.md §2）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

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

EntityKind = Literal["character", "place", "item", "faction", "concept"]
EntityStatus = Literal["active", "archived"]
OriginKind = Literal["blank", "sample", "imported", "forked"]
Layer = Literal["world", "channel"]
Scope = Literal["common", "secret"]
Presentation = Literal["boxed", "gm_notes"]
ProvenanceKind = Literal["import", "handwritten", "driver", "adopted", "picked", "promoted", "revision"]
AuthorRole = Literal["driver", "seat", "system", "importer"]
TerminationCause = Literal["event", "resolution", "revision", "retract"]


@dataclass(frozen=True, kw_only=True)
class Origin:
    kind: OriginKind = "blank"
    source_ref: str | None = None


@dataclass(frozen=True, kw_only=True)
class World:
    id: WorldId
    name: str
    description: str = ""
    origin: Origin = field(default_factory=Origin)
    license_note: str | None = None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class WorldStats:
    """世界卡片上的计数（活跃人物 / 活跃实体 / 世界层设定 / 未归档剧本）。"""

    characters: int = 0
    entities: int = 0
    facts: int = 0
    channels: int = 0


@dataclass(frozen=True, kw_only=True)
class CharacterProfile:
    entity_id: EntityId
    persona: str = ""
    voice: str = ""
    motivation: str = ""
    initial_beliefs: tuple[str, ...] = ()
    play_notes: str = ""
    sheet: dict[str, Any] | None = None


@dataclass(frozen=True, kw_only=True)
class ProfilePatch:
    """角色档案的部分更新：``None`` = 不改这一项。"""

    persona: str | None = None
    voice: str | None = None
    motivation: str | None = None
    initial_beliefs: tuple[str, ...] | None = None
    play_notes: str | None = None
    sheet: dict[str, Any] | None = None  # 规则书角色卡：形状由规则引擎决定（开放结构）

    def is_empty(self) -> bool:
        return all(getattr(self, f) is None for f in self.__dataclass_fields__)


@dataclass(frozen=True, kw_only=True)
class Entity:
    id: EntityId
    world_id: WorldId
    kind: EntityKind
    name: str
    aliases: tuple[str, ...] = ()
    summary: str = ""
    attributes: dict[str, Any] = field(default_factory=dict)
    avatar_ref: str | None = None
    status: EntityStatus = "active"
    profile: CharacterProfile | None = None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class Knowledge:
    scope: Scope = "common"
    known_by: tuple[EntityId, ...] = ()

    def knows(self, entity_id: EntityId | None) -> bool:
        """``known(k, entity)``：fact、素材、关系图共用的同一个谓词（D-051）。"""
        return self.scope == "common" or (entity_id is not None and entity_id in self.known_by)


@dataclass(frozen=True, kw_only=True)
class Provenance:
    kind: ProvenanceKind
    author_role: AuthorRole
    source_event_ids: tuple[EventId, ...] = ()
    source_fact_id: FactId | None = None
    source_candidate_id: CandidateId | None = None
    import_job_id: ImportId | None = None
    import_source_id: str | None = None


@dataclass(frozen=True, kw_only=True)
class Fact:
    id: FactId
    world_id: WorldId
    layer: Layer
    channel_id: ChannelId | None = None
    born_act_id: ActId | None = None
    statement: str
    structured: Triple | None = None
    knowledge: Knowledge = field(default_factory=Knowledge)
    presentation: Presentation = "boxed"
    provenance: Provenance
    revision_of: FactId | None = None
    tags: tuple[str, ...] = ()
    created_at: datetime


@dataclass(frozen=True, kw_only=True)
class FactTermination:
    id: TerminationId
    fact_id: FactId
    act_id: ActId | None
    cause: TerminationCause
    cause_ref: str | None = None
    note: str | None = None
    created_at: datetime


@dataclass(frozen=True, kw_only=True)
class FactDraft:
    """``CreateFact`` 的输入；构造约束见 ``validate_fact_draft``。"""

    world_id: WorldId
    layer: Layer
    statement: str
    provenance: Provenance
    channel_id: ChannelId | None = None
    born_act_id: ActId | None = None
    structured: Triple | None = None
    knowledge: Knowledge = field(default_factory=Knowledge)
    presentation: Presentation | None = None
    revision_of: FactId | None = None
    tags: tuple[str, ...] = ()


def default_presentation(knowledge: Knowledge) -> Presentation:
    return "boxed" if knowledge.scope == "common" else "gm_notes"
