"""Principals, sessions and invitations."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.ids import GameId, InviteId, PrincipalId, SeatId

PrincipalKind = Literal["owner", "guest"]


@dataclass(frozen=True, kw_only=True)
class Principal:
    id: PrincipalId
    kind: PrincipalKind
    display_name: str = ""
    avatar_ref: str | None = None
    created_at: datetime

    @property
    def is_owner(self) -> bool:
        return self.kind == "owner"


@dataclass(frozen=True, kw_only=True)
class Session:
    """The raw credential is returned only when the session is created."""

    token_hash: str
    principal_id: PrincipalId
    game_id: GameId | None = None
    expires_at: datetime
    created_at: datetime


@dataclass(frozen=True, kw_only=True)
class Invite:
    id: InviteId
    game_id: GameId
    seat_id: SeatId
    token_hash: str
    expires_at: datetime
    claimed_by: PrincipalId | None = None
    claimed_at: datetime | None = None
    created_at: datetime


@dataclass(frozen=True, kw_only=True)
class Authenticated:
    principal: Principal
    session: Session | None = None


@dataclass(frozen=True, kw_only=True)
class ClaimedSession:
    session: Session
    principal: Principal
    game_id: GameId
    seat_id: SeatId
    token: str  # Return the plaintext credential only once.


class AuthRequired(DomainError):
    def __init__(self, message: str = "Sign in first", details: Mapping[str, object] | None = None) -> None:
        super().__init__(ErrorCode.E_AUTH_REQUIRED, message, details)
