"""Authoring sessions, reviewed operations and messages."""

import json
import logging
from datetime import datetime
from typing import Any, Self, override

from fireside_authoring.domain.model import (
    AuthoringMessage,
    AuthoringSession,
    AuthoringTarget,
    Citation,
    MessageRole,
    Operation,
    Proposal,
    ProposalStatus,
)
from fireside_kernel.ids import AuthoringMessageId, AuthoringProposalId, AuthoringSessionId, ModuleId, WorldId
from pydantic import TypeAdapter
from sqlalchemy import CheckConstraint, Dialect, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from fireside_store.orm.base import Base
from fireside_store.orm.types import JsonOf

logger = logging.getLogger(__name__)

_OPERATIONS_ADAPTER = TypeAdapter(tuple[Operation, ...])


class _StoredOperations(TypeDecorator[tuple[Operation, ...]]):
    """Persist Operation objects with their server-only staging metadata in operations_json."""

    impl = Text
    cache_ok = True

    @override
    def process_bind_param(self, value: tuple[Operation, ...] | None, dialect: Dialect) -> str | None:
        if value is None:
            return None
        return json.dumps([op.to_storage_dict() for op in value], ensure_ascii=False)

    @override
    def process_result_value(self, value: Any, dialect: Dialect) -> tuple[Operation, ...] | None:
        if value is None:
            return None
        return _OPERATIONS_ADAPTER.validate_json(value)


class AuthoringSessionEntity(Base):
    __tablename__ = "authoring_sessions"

    id: Mapped[AuthoringSessionId] = mapped_column(primary_key=True)
    world_id: Mapped[WorldId] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"), index=True)
    module_id: Mapped[ModuleId | None] = mapped_column(ForeignKey("modules.id", ondelete="CASCADE"), index=True)
    title: Mapped[str]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]

    def to_domain(self) -> AuthoringSession:
        return AuthoringSession(
            id=self.id,
            world_id=self.world_id,
            module_id=self.module_id,
            title=self.title,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    @classmethod
    def from_domain(cls, value: AuthoringSession) -> Self:
        return cls(
            id=value.id,
            world_id=value.world_id,
            module_id=value.module_id,
            title=value.title,
            created_at=value.created_at,
            updated_at=value.updated_at,
        )


class AuthoringProposalEntity(Base):
    __tablename__ = "authoring_proposals"
    __table_args__ = (
        CheckConstraint("status IN ('pending','applied','rejected')", name="status"),
        CheckConstraint("revision >= 0", name="revision"),
        CheckConstraint("json_valid(operations_json)", name="operations_json"),
        CheckConstraint("json_valid(citations_json)", name="citations_json"),
        CheckConstraint("json_valid(applied_operation_indexes_json)", name="applied_operation_indexes_json"),
        CheckConstraint("json_valid(result_ids_json)", name="result_ids_json"),
        CheckConstraint("target_json IS NULL OR json_valid(target_json)", name="target_json"),
    )

    id: Mapped[AuthoringProposalId] = mapped_column(primary_key=True)
    world_id: Mapped[WorldId] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"), index=True)
    module_id: Mapped[ModuleId | None] = mapped_column(ForeignKey("modules.id", ondelete="CASCADE"), index=True)
    target: Mapped[AuthoringTarget | None] = mapped_column("target_json", JsonOf(AuthoringTarget))
    session_id: Mapped[AuthoringSessionId | None] = mapped_column(
        ForeignKey("authoring_sessions.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[ProposalStatus] = mapped_column(Text)
    summary: Mapped[str]
    operations: Mapped[tuple[Operation, ...]] = mapped_column("operations_json", _StoredOperations())
    citations: Mapped[tuple[Citation, ...]] = mapped_column("citations_json", JsonOf(tuple[Citation, ...]))
    base_revision: Mapped[str]
    revision: Mapped[int]
    applied_operation_indexes: Mapped[tuple[int, ...]] = mapped_column(
        "applied_operation_indexes_json", JsonOf(tuple[int, ...])
    )
    result_ids: Mapped[tuple[str, ...]] = mapped_column("result_ids_json", JsonOf(tuple[str, ...]))
    created_at: Mapped[datetime]
    resolved_at: Mapped[datetime | None]

    def to_domain(self) -> Proposal:
        return Proposal(
            id=self.id,
            world_id=self.world_id,
            module_id=self.module_id,
            target=self.target,
            session_id=self.session_id,
            status=self.status,
            summary=self.summary,
            operations=self.operations,
            citations=self.citations,
            base_revision=self.base_revision,
            created_at=self.created_at,
            resolved_at=self.resolved_at,
            applied_operation_indexes=self.applied_operation_indexes,
            result_ids=self.result_ids,
            revision=self.revision,
        )

    @classmethod
    def from_domain(cls, value: Proposal) -> Self:
        return cls(
            id=value.id,
            world_id=value.world_id,
            module_id=value.module_id,
            target=value.target,
            session_id=value.session_id,
            status=value.status,
            summary=value.summary,
            operations=value.operations,
            citations=value.citations,
            base_revision=value.base_revision,
            revision=value.revision,
            applied_operation_indexes=value.applied_operation_indexes,
            result_ids=value.result_ids,
            created_at=value.created_at,
            resolved_at=value.resolved_at,
        )


class AuthoringMessageEntity(Base):
    __tablename__ = "authoring_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user','assistant')", name="role"),
        CheckConstraint("json_valid(citations_json)", name="citations_json"),
        CheckConstraint("target_json IS NULL OR json_valid(target_json)", name="target_json"),
    )

    id: Mapped[AuthoringMessageId] = mapped_column(primary_key=True)
    session_id: Mapped[AuthoringSessionId] = mapped_column(
        ForeignKey("authoring_sessions.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[MessageRole] = mapped_column(Text)
    content: Mapped[str]
    proposal_id: Mapped[AuthoringProposalId | None] = mapped_column(
        ForeignKey("authoring_proposals.id", ondelete="SET NULL")
    )
    citations: Mapped[tuple[Citation, ...]] = mapped_column("citations_json", JsonOf(tuple[Citation, ...]))
    created_at: Mapped[datetime]
    target: Mapped[AuthoringTarget | None] = mapped_column("target_json", JsonOf(AuthoringTarget))

    def to_domain(self) -> AuthoringMessage:
        return AuthoringMessage(
            id=self.id,
            session_id=self.session_id,
            role=self.role,
            content=self.content,
            proposal_id=self.proposal_id,
            citations=self.citations,
            created_at=self.created_at,
            target=self.target,
        )

    @classmethod
    def from_domain(cls, value: AuthoringMessage) -> Self:
        return cls(
            id=value.id,
            session_id=value.session_id,
            role=value.role,
            content=value.content,
            proposal_id=value.proposal_id,
            citations=value.citations,
            created_at=value.created_at,
            target=value.target,
        )
