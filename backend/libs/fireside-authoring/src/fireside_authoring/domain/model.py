"""审阅提案是不可变快照；模型不能直接调用写入操作。"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from fireside_agents.model import LoopName
from fireside_kernel.ids import AuthoringMessageId, AuthoringProposalId, AuthoringSessionId, EntityId, FactId, WorldId
from fireside_llm import Message
from fireside_world.domain.model import Entity, EntityKind, Fact, World
from pydantic import BaseModel, ConfigDict, Field

AuthoringMode = Literal["ask", "edit"]
MessageRole = Literal["user", "assistant"]
ProposalStatus = Literal["pending", "applied", "rejected"]


class Citation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    kind: Literal["world", "entity", "fact", "web", "document", "story"]
    id: str
    label: str
    excerpt: str
    url: str | None = None


class ProfileDraft(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    persona: str | None = None
    voice: str | None = None
    motivation: str | None = None
    initial_beliefs: tuple[str, ...] | None = None
    play_notes: str | None = None


class KnowledgeDraft(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    scope: Literal["common", "secret"] = "common"
    known_by: tuple[EntityId, ...] = ()


class BeforeState(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    name: str | None = None
    summary: str | None = None
    aliases: tuple[str, ...] | None = None
    profile: ProfileDraft | None = None
    statement: str | None = None
    description: str | None = None
    knowledge: KnowledgeDraft | None = None


class Operation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    action: Literal["create_entity", "update_entity", "create_fact", "revise_fact", "update_world"]
    entity_id: EntityId | None = None
    fact_id: FactId | None = None
    kind: EntityKind | None = None
    name: str | None = Field(default=None, max_length=200)
    summary: str | None = Field(default=None, max_length=20000)
    aliases: tuple[str, ...] | None = None
    profile: ProfileDraft | None = None
    statement: str | None = Field(default=None, max_length=20000)
    subject: str | None = None
    predicate: str | None = None
    object: str | None = None
    description: str | None = Field(default=None, max_length=20000)
    before: BeforeState | None = None
    knowledge: KnowledgeDraft | None = None


class GenerationRequest(BaseModel):
    """发给模型的创作请求：最后一条 user 消息就是它的 JSON。资料只来自服务端快照与可信检索。"""

    model_config = ConfigDict(frozen=True, extra="forbid")
    world_id: WorldId
    world_name: str
    mode: AuthoringMode
    prompt: str
    entity_id: EntityId | None = None
    context_entity_id: EntityId | None = None
    kind: EntityKind | None = None
    selected_text: str = ""
    sources: tuple[Citation, ...] = ()
    predicates: tuple[str, ...] = ()
    history: tuple[Message, ...] = ()
    proposal_history: str = ""


class SearchCapabilities(BaseModel):
    """联网检索是否可用（设置页与创作面板据此显示开关）。"""

    model_config = ConfigDict(frozen=True)
    provider: str
    available: bool
    label: str
    reason: str | None = None


class AuthoringOutput(BaseModel):
    """仅候选内容；引用只能取自服务端给出的资料。"""

    model_config = ConfigDict(extra="forbid")
    answer: str = Field(min_length=1, max_length=30000)
    operations: tuple[Operation, ...] = Field(default=(), max_length=30)
    citation_ids: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class AuthoringSession:
    id: AuthoringSessionId
    world_id: WorldId
    title: str
    created_at: datetime
    updated_at: datetime
    loop: LoopName = "pydantic_ai"
    model: str | None = None


@dataclass(frozen=True, kw_only=True)
class AuthoringMessage:
    id: AuthoringMessageId
    session_id: AuthoringSessionId
    role: MessageRole
    content: str
    proposal_id: AuthoringProposalId | None = None
    citations: tuple[Citation, ...] = ()
    created_at: datetime


@dataclass(frozen=True, kw_only=True)
class Proposal:
    id: AuthoringProposalId
    world_id: WorldId
    session_id: AuthoringSessionId | None
    status: ProposalStatus
    summary: str
    operations: tuple[Operation, ...]
    citations: tuple[Citation, ...]
    base_revision: str
    created_at: datetime
    resolved_at: datetime | None = None
    applied_operation_indexes: tuple[int, ...] = ()
    result_ids: tuple[str, ...] = ()
    revision: int = 0


@dataclass(frozen=True, kw_only=True)
class SessionDetail:
    session: AuthoringSession
    messages: tuple[AuthoringMessage, ...]
    proposals: tuple[Proposal, ...]


@dataclass(frozen=True, kw_only=True)
class MessageResult:
    session: AuthoringSession
    message: AuthoringMessage
    proposal: Proposal | None


@dataclass(frozen=True, kw_only=True)
class PreparedReply:
    session: AuthoringSession
    content: str
    output: AuthoringOutput
    proposal: Proposal | None
    citations: tuple[Citation, ...]
    last_message_id: AuthoringMessageId | None


@dataclass(frozen=True, kw_only=True)
class WorldSnapshot:
    world: World
    entities: tuple[Entity, ...]
    facts: tuple[Fact, ...]
    revision: str
