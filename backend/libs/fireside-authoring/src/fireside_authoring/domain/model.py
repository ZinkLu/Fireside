"""Reviewable changes, sessions and citations."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from fireside_kernel.ids import (
    AuthoringMessageId,
    AuthoringProposalId,
    AuthoringSessionId,
    EntityId,
    ModuleId,
    WorldId,
)
from fireside_llm import Message
from fireside_world.domain.model import Entity, TreeNode, World
from fireside_world.domain.modules import Module
from pydantic import BaseModel, ConfigDict, Field, JsonValue

AuthoringMode = Literal["ask", "edit"]
MessageRole = Literal["user", "assistant"]
ProposalStatus = Literal["pending", "applied", "rejected"]
EXCERPT_TRUNCATED = "\n\n[Excerpt truncated. Continue with read_wiki.]"


class AuthoringTarget(BaseModel):
    """Capture the target at submission so navigation cannot retarget a reply."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    world_id: WorldId
    module_id: ModuleId | None = None
    name: str
    revision: str
    entity_id: EntityId | None = None
    selected_text: str = ""


class Citation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    kind: Literal["world", "module", "entity", "web"]
    id: str
    label: str
    excerpt: str
    url: str | None = None


class BeforeState(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    name: str | None = None
    body_markdown: str | None = None
    doc_type: str | None = None
    summary: str | None = None
    attributes: dict[str, JsonValue] | None = None
    aliases: tuple[str, ...] | None = None
    description: str | None = None
    file_tree: tuple[TreeNode, ...] | None = None


class DraftOperation(BeforeState):
    """A proposed change within the current container."""

    action: Literal["create_entity", "update_entity", "update_world", "update_module", "replace_tree"]
    entity_id: EntityId | None = None


class Operation(DraftOperation):
    before: BeforeState | None = None


class GenerationRequest(BaseModel):
    """Source-grounded request sent to the authoring model."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    target: AuthoringTarget
    mode: AuthoringMode
    prompt: str
    sources: tuple[Citation, ...] = ()
    history: tuple[Message, ...] = ()
    proposal_history: str = ""
    document_types: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    file_tree: tuple[TreeNode, ...] = ()
    file_tree_truncated: bool = False


class SearchCapabilities(BaseModel):
    """Search provider availability and display metadata."""

    model_config = ConfigDict(frozen=True)
    provider: str
    available: bool
    label: str
    reason: str | None = None


class AuthoringOutput(BaseModel):
    """Proposed operations and the source IDs supporting the answer."""

    model_config = ConfigDict(extra="forbid")
    answer: str = Field(min_length=1, max_length=30000)
    operations: tuple[DraftOperation, ...] = Field(default=(), max_length=30)
    citation_ids: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class AuthoringSession:
    id: AuthoringSessionId
    world_id: WorldId
    title: str
    created_at: datetime
    updated_at: datetime
    module_id: ModuleId | None = None


@dataclass(frozen=True, kw_only=True)
class AuthoringMessage:
    id: AuthoringMessageId
    session_id: AuthoringSessionId
    role: MessageRole
    content: str
    proposal_id: AuthoringProposalId | None = None
    citations: tuple[Citation, ...] = ()
    created_at: datetime
    target: AuthoringTarget | None = None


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
    module_id: ModuleId | None = None
    target: AuthoringTarget | None = None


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
    target: AuthoringTarget | None = None


@dataclass(frozen=True, kw_only=True)
class Snapshot:
    """Current world or module workspace and its revision."""

    world: World
    entities: tuple[Entity, ...]
    revision: str
    module: Module | None = None

    @property
    def name(self) -> str:
        return self.module.title if self.module else self.world.name

    @property
    def description(self) -> str:
        return self.module.seed if self.module else self.world.description
