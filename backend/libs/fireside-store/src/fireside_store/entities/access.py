"""Persistent principals, invitations and guest sessions."""

from datetime import datetime
from typing import Self

from fireside_access.domain.model import Invite, Principal, PrincipalKind, Session
from fireside_kernel.ids import GameId, InviteId, PrincipalId, SeatId
from sqlalchemy import CheckConstraint, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from fireside_store.orm.base import Base


class PrincipalEntity(Base):
    __tablename__ = "principals"
    __table_args__ = (
        CheckConstraint("kind IN ('owner','guest')", name="kind"),
        Index("uq_principals_owner", "kind", unique=True, sqlite_where=text("kind = 'owner'")),
    )

    id: Mapped[PrincipalId] = mapped_column(primary_key=True)
    kind: Mapped[PrincipalKind] = mapped_column(Text)
    created_at: Mapped[datetime]
    display_name: Mapped[str] = mapped_column(default="", server_default=text("''"))
    avatar_ref: Mapped[str | None] = mapped_column(default=None)

    def to_domain(self) -> Principal:
        return Principal(
            id=self.id,
            kind=self.kind,
            display_name=self.display_name,
            avatar_ref=self.avatar_ref,
            created_at=self.created_at,
        )

    @classmethod
    def from_domain(cls, p: Principal) -> Self:
        return cls(
            id=p.id,
            kind=p.kind,
            created_at=p.created_at,
            display_name=p.display_name,
            avatar_ref=p.avatar_ref,
        )


class SessionEntity(Base):
    __tablename__ = "sessions"
    __table_args__ = (Index("idx_sessions_principal", "principal_id"),)

    token_hash: Mapped[str] = mapped_column(primary_key=True)
    principal_id: Mapped[PrincipalId] = mapped_column(ForeignKey("principals.id"))
    expires_at: Mapped[datetime]
    created_at: Mapped[datetime]
    game_id: Mapped[GameId | None] = mapped_column(ForeignKey("games.id", ondelete="CASCADE"), default=None)

    def to_domain(self) -> Session:
        return Session(
            token_hash=self.token_hash,
            principal_id=self.principal_id,
            game_id=self.game_id,
            expires_at=self.expires_at,
            created_at=self.created_at,
        )

    @classmethod
    def from_domain(cls, s: Session) -> Self:
        return cls(
            token_hash=s.token_hash,
            principal_id=s.principal_id,
            expires_at=s.expires_at,
            created_at=s.created_at,
            game_id=s.game_id,
        )


class InviteEntity(Base):
    __tablename__ = "invites"

    id: Mapped[InviteId] = mapped_column(primary_key=True)
    game_id: Mapped[GameId] = mapped_column(ForeignKey("games.id", ondelete="CASCADE"))
    seat_id: Mapped[SeatId] = mapped_column(ForeignKey("seats.id", ondelete="CASCADE"))
    token_hash: Mapped[str] = mapped_column(unique=True)
    expires_at: Mapped[datetime]
    created_at: Mapped[datetime]
    claimed_by: Mapped[PrincipalId | None] = mapped_column(ForeignKey("principals.id"), default=None)
    claimed_at: Mapped[datetime | None] = mapped_column(default=None)

    def to_domain(self) -> Invite:
        return Invite(
            id=self.id,
            game_id=self.game_id,
            seat_id=self.seat_id,
            token_hash=self.token_hash,
            expires_at=self.expires_at,
            claimed_by=self.claimed_by,
            claimed_at=self.claimed_at,
            created_at=self.created_at,
        )

    @classmethod
    def from_domain(cls, i: Invite) -> Self:
        return cls(
            id=i.id,
            game_id=i.game_id,
            seat_id=i.seat_id,
            token_hash=i.token_hash,
            expires_at=i.expires_at,
            created_at=i.created_at,
            claimed_by=i.claimed_by,
            claimed_at=i.claimed_at,
        )


__all__ = ["InviteEntity", "PrincipalEntity", "SessionEntity"]
