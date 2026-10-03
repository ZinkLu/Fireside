"""创作历史与提案独立于演出 Agent 表。"""

import logging
from datetime import datetime
from typing import Self

from fireside_authoring.domain.model import AuthoringMessage, AuthoringSession, Proposal
from sqlalchemy import CheckConstraint, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from fireside_store.orm.base import Base
from fireside_store.orm.types import JsonOf

logger = logging.getLogger(__name__)


class AuthoringSessionEntity(Base):
    __tablename__ = "authoring_sessions"
    __table_args__ = (CheckConstraint("json_valid(data_json)", name="data_json"),)
    id: Mapped[str] = mapped_column(primary_key=True)
    world_id: Mapped[str] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"), index=True)
    updated_at: Mapped[datetime]
    data: Mapped[AuthoringSession] = mapped_column("data_json", JsonOf(AuthoringSession))

    def to_domain(self) -> AuthoringSession:
        return self.data

    @classmethod
    def from_domain(cls, value: AuthoringSession) -> Self:
        return cls(id=value.id, world_id=value.world_id, updated_at=value.updated_at, data=value)


class AuthoringMessageEntity(Base):
    __tablename__ = "authoring_messages"
    __table_args__ = (CheckConstraint("json_valid(data_json)", name="data_json"),)
    id: Mapped[str] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("authoring_sessions.id", ondelete="CASCADE"), index=True)
    data: Mapped[AuthoringMessage] = mapped_column("data_json", JsonOf(AuthoringMessage))

    def to_domain(self) -> AuthoringMessage:
        return self.data

    @classmethod
    def from_domain(cls, value: AuthoringMessage) -> Self:
        return cls(id=value.id, session_id=value.session_id, data=value)


class AuthoringProposalEntity(Base):
    __tablename__ = "authoring_proposals"
    __table_args__ = (CheckConstraint("json_valid(data_json)", name="data_json"),)
    id: Mapped[str] = mapped_column(primary_key=True)
    world_id: Mapped[str] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"), index=True)
    session_id: Mapped[str | None] = mapped_column(ForeignKey("authoring_sessions.id", ondelete="CASCADE"), index=True)
    data: Mapped[Proposal] = mapped_column("data_json", JsonOf(Proposal))

    def to_domain(self) -> Proposal:
        return self.data

    @classmethod
    def from_domain(cls, value: Proposal) -> Self:
        return cls(id=value.id, world_id=value.world_id, session_id=value.session_id, data=value)
