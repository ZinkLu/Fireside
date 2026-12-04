"""Reviewable changes, sessions and citations."""

from datetime import datetime
from typing import Any, Literal, override

from pydantic import BaseModel, ConfigDict, Field, GetJsonSchemaHandler, JsonValue
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import core_schema

from fireside.models.base import FrozenModel
from fireside.models.ids import AuthoringMessageId, AuthoringProposalId, AuthoringSessionId, EntityId, ModuleId, WorldId
from fireside.models.llm import Message
from fireside.models.module import Module
from fireside.models.world import CharacterSeat, Entity, TreeNode, World

AuthoringMode = Literal["ask", "edit"]
MessageRole = Literal["user", "assistant"]
ProposalStatus = Literal["pending", "applied", "rejected"]
MergeStatus = Literal["clean", "needs_review"]
ConflictResolutionChoice = Literal["use_proposal", "keep_current", "manual"]
# Static fallback marker used only when static_context clips prefilled excerpts to max_context_chars.
EXCERPT_TRUNCATED = "\n\n[Excerpt truncated. Continue with read_wiki.]"
MAX_PROPOSAL_OPERATIONS = 30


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


_SERVER_ONLY_OPERATION_FIELDS = frozenset(
    {"body_base", "body_update", "tree_ops", "temp_id", "parent_id", "depends_on", "provides", "before_seat"}
)


class OperationConflict(BaseModel):
    """Three-way conflict details attached when an operation needs author review before applying."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    reason: str
    detail: str = ""
    conflicting_fields: tuple[str, ...] = ()
    base: BeforeState | None = None
    ours: BeforeState | None = None
    theirs: BeforeState | None = None
    current_fingerprint: str | None = None


class OperationResolution(BaseModel):
    """Per-operation author decision supplied when retrying apply after conflict review."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    operation_index: int = Field(ge=0)
    choice: ConflictResolutionChoice
    expected_fingerprint: str | None = None
    name: str | None = None
    body_markdown: str | None = None
    doc_type: str | None = None
    summary: str | None = None
    attributes: dict[str, JsonValue] | None = None
    aliases: tuple[str, ...] | None = None
    description: str | None = None
    file_tree: tuple[TreeNode, ...] | None = None


class Operation(DraftOperation):
    before: BeforeState | None = None
    merge_status: MergeStatus | None = None
    conflict: OperationConflict | None = None
    # Server-only staging metadata persisted in operations_json and omitted from the HTTP contract.
    body_base: str | None = Field(default=None, exclude=True)
    body_update: str | None = Field(default=None, exclude=True)
    tree_ops: tuple[dict[str, JsonValue], ...] | None = Field(default=None, exclude=True)
    temp_id: str | None = Field(default=None, exclude=True)
    parent_id: str | None = Field(default=None, exclude=True)
    depends_on: tuple[str, ...] | None = Field(default=None, exclude=True)
    provides: tuple[str, ...] | None = Field(default=None, exclude=True)
    #: Seat the updated document held, so a proposal that changes its type shows the seat it drops.
    before_seat: CharacterSeat | None = Field(default=None, exclude=True)

    @classmethod
    @override
    def __get_pydantic_json_schema__(
        cls, core_schema_obj: core_schema.CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        schema = handler(core_schema_obj)
        resolved = handler.resolve_ref_schema(schema)
        props = resolved.get("properties")
        if isinstance(props, dict):
            for key in _SERVER_ONLY_OPERATION_FIELDS:
                props.pop(key, None)
        return schema

    def to_storage_dict(self) -> dict[str, Any]:
        """Serialize public fields plus non-null server-only staging metadata for SQLite storage."""
        data: dict[str, Any] = self.model_dump(mode="json")
        for key in _SERVER_ONLY_OPERATION_FIELDS:
            value = getattr(self, key)
            if value is not None:
                data[key] = list(value) if isinstance(value, tuple) else value
        return data


class GenerationRequest(BaseModel):
    """Static fallback payload sent when context_strategy='static' or supports_tools=False.

    Progressive requests build a fixed-size brief instead and never serialize file_tree or prefilled sources.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")
    target: AuthoringTarget
    mode: AuthoringMode
    prompt: str
    sources: tuple[Citation, ...] = ()
    history: tuple[Message, ...] = ()
    proposal_history: str = ""
    document_types: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    # Retained strictly for the static fallback path (used by _fit_file_tree and static replace_tree prompts).
    file_tree: tuple[TreeNode, ...] = ()
    file_tree_truncated: bool = False


class SearchCapabilities(BaseModel):
    """Search provider availability and display metadata."""

    model_config = ConfigDict(frozen=True)
    provider: str
    available: bool
    label: str
    reason: str | None = None


class AuthoringAnswer(BaseModel):
    """Final assistant response and supporting source IDs when edits are staged via tools."""

    model_config = ConfigDict(extra="forbid")
    answer: str = Field(min_length=1, max_length=30000)
    citation_ids: tuple[str, ...] = ()


class AuthoringOutput(BaseModel):
    """Proposed operations and the source IDs supporting the answer."""

    model_config = ConfigDict(extra="forbid")
    answer: str = Field(min_length=1, max_length=30000)
    operations: tuple[DraftOperation, ...] = Field(default=(), max_length=MAX_PROPOSAL_OPERATIONS)
    citation_ids: tuple[str, ...] = ()


class AuthoringSession(FrozenModel):
    id: AuthoringSessionId
    world_id: WorldId
    title: str
    created_at: datetime
    updated_at: datetime
    module_id: ModuleId | None = None


class AuthoringMessage(FrozenModel):
    id: AuthoringMessageId
    session_id: AuthoringSessionId
    role: MessageRole
    content: str
    proposal_id: AuthoringProposalId | None = None
    citations: tuple[Citation, ...] = ()
    created_at: datetime
    target: AuthoringTarget | None = None


class Proposal(FrozenModel):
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


class SessionDetail(FrozenModel):
    session: AuthoringSession
    messages: tuple[AuthoringMessage, ...]
    proposals: tuple[Proposal, ...]


class MessageResult(FrozenModel):
    session: AuthoringSession
    message: AuthoringMessage
    proposal: Proposal | None


class PreparedReply(FrozenModel):
    session: AuthoringSession
    content: str
    output: AuthoringOutput
    proposal: Proposal | None
    citations: tuple[Citation, ...]
    last_message_id: AuthoringMessageId | None
    target: AuthoringTarget | None = None


class Snapshot(FrozenModel):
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
