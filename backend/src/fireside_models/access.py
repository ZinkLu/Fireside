"""Principals, sessions and invitations."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fireside_models.base import FrozenModel
from fireside_models.ids import GameId, InviteId, PrincipalId, SeatId

PrincipalKind = Literal["owner", "guest"]


class Principal(FrozenModel):
    id: PrincipalId
    kind: PrincipalKind
    display_name: str = ""
    avatar_ref: str | None = None
    created_at: datetime

    @property
    def is_owner(self) -> bool:
        return self.kind == "owner"


class Session(FrozenModel):
    """The raw credential is returned only when the session is created."""

    token_hash: str
    principal_id: PrincipalId
    game_id: GameId | None = None
    expires_at: datetime
    created_at: datetime


class Invite(FrozenModel):
    id: InviteId
    game_id: GameId
    seat_id: SeatId
    token_hash: str
    expires_at: datetime
    claimed_by: PrincipalId | None = None
    claimed_at: datetime | None = None
    created_at: datetime


class Authenticated(FrozenModel):
    principal: Principal
    session: Session | None = None


class ClaimedSession(FrozenModel):
    session: Session
    principal: Principal
    game_id: GameId
    seat_id: SeatId
    token: str  # Return the plaintext credential only once.
