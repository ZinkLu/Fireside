"""抽取的受限输出 schema（pydantic；11-import.md §4.4 / §4.6）与抽取上下文。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from fireside_kernel.ids import ImportId, WorldId
from pydantic import BaseModel, Field

from fireside_import.domain.job import SourceKind

PREDICATES: tuple[str, ...] = (
    "located_in",
    "status_is",
    "owns",
    "related_to",
    "knows",
    "believes",
    "wants",
    "hostile_to",
    "allied_with",
    "member_of",
    "has_trait",
    "owes",
    "holds",
)
Predicate = Literal[
    "located_in",
    "status_is",
    "owns",
    "related_to",
    "knows",
    "believes",
    "wants",
    "hostile_to",
    "allied_with",
    "member_of",
    "has_trait",
    "owes",
    "holds",
]
EntityKindLit = Literal["character", "place", "item", "faction", "concept"]


@dataclass(frozen=True, kw_only=True)
class ExtractionContext:
    source_kind: SourceKind = "rulebook"
    world_name: str = ""
    known_entities: tuple[str, ...] = ()
    predicates: tuple[str, ...] = PREDICATES
    section_path: tuple[str, ...] = ()
    job_id: ImportId | None = None
    world_id: WorldId | None = None


class ExtractedProfile(BaseModel):
    persona: str = ""
    voice: str = ""
    motivation: str = ""
    initial_beliefs: list[str] = Field(default_factory=list)
    play_notes: str = ""


class SourceSpan(BaseModel):
    start: int = 0
    end: int = 0


class ExtractedEntity(BaseModel):
    kind: EntityKindLit
    name: str = Field(min_length=1)
    aliases: list[str] = Field(default_factory=list)
    summary: str = ""
    attributes: dict[str, str] = Field(default_factory=dict)
    profile: ExtractedProfile | None = None
    source_span: SourceSpan | None = None


class ExtractedTriple(BaseModel):
    subject_name: str
    predicate: Predicate
    object_name: str | None = None
    literal: str | None = None
    qualifier: str | None = None


class ExtractedFact(BaseModel):
    statement: str = Field(min_length=1)
    structured: ExtractedTriple | None = None
    scope: Literal["common"] = "common"
    presentation: Literal["boxed", "gm_notes"] | None = None
    tags: list[str] = Field(default_factory=list)
    source_span: SourceSpan | None = None


class RulebookExtraction(BaseModel):
    entities: list[ExtractedEntity] = Field(default_factory=list)
    facts: list[ExtractedFact] = Field(default_factory=list)


# ---------------------------------------------------------------- 剧本（P2）
class SceneSpan(BaseModel):
    title: str = ""
    start: int
    end: int


class SceneSplit(BaseModel):
    scenes: list[SceneSpan] = Field(default_factory=list)


class SceneLine(BaseModel):
    speaker: str | None = None
    kind: Literal["speech", "narration", "action"]
    text: str = Field(min_length=1)


class SceneClaim(BaseModel):
    speaker: str
    statement: str = Field(min_length=1)


class NarratedFact(BaseModel):
    statement: str = Field(min_length=1)
    structured: ExtractedTriple | None = None


class SceneReveal(BaseModel):
    """信息 I 在本场被揭示给谁；``as_new`` = 接收者表现为第一次得知。"""

    info: str = Field(min_length=1)
    to: list[str] = Field(default_factory=list)
    as_new: bool = True


class SceneExtraction(BaseModel):
    title: str = ""
    present: list[str] = Field(default_factory=list)
    is_private: bool = False
    place: str | None = None
    time: str | None = None
    lines: list[SceneLine] = Field(default_factory=list)
    claims: list[SceneClaim] = Field(default_factory=list)
    narrated_facts: list[NarratedFact] = Field(default_factory=list)
    reveals: list[SceneReveal] = Field(default_factory=list)
