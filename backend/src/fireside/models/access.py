"""Principals, sessions and invitations."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fireside.models.base import FrozenModel
from fireside.models.ids import GameId, InviteId, PrincipalId, SeatId
from fireside.models.media import ImageView
from fireside.models.play import OccupantKind

PrincipalKind = Literal["owner", "guest"]
InvitePreviewStatus = Literal["valid", "expired", "claimed", "seat_occupied"]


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


class InvitePreview(FrozenModel):
    """Public, spoiler-free preview of an invitation before claiming."""

    status: InvitePreviewStatus
    expires_at: datetime
    game_title: str | None = None
    module_title: str | None = None
    seat_name: str | None = None
    seat_summary: str | None = None
    seat_portrait: ImageView | None = None
    hosting_mode: OccupantKind | None = None
    seated_count: int | None = None
