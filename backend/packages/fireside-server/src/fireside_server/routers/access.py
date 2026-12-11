"""Owner and invite endpoints."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, Request, Response
from fireside_kernel.net import hostname_of, is_loopback_name
from pydantic import AwareDatetime, BaseModel, Field

from fireside_models.access import InvitePreviewStatus, Principal
from fireside_models.ids import GameId, InviteId, SeatId
from fireside_models.media import ImageView
from fireside_models.play import OccupantKind
from fireside_server.container import ServerContainer
from fireside_server.deps import (
    current_principal,
    get_container,
    invite_service,
    owner_only,
    read,
    request_limit_key,
    write,
)

if TYPE_CHECKING:
    from fireside_access.service.invites import InviteService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["access"])


class MeOut(BaseModel):
    principal: Principal
    is_guest: bool
    #: Guest credentials are bound to a single seat in one game.
    game_id: GameId | None = None
    seat_id: SeatId | None = None


class InviteIn(BaseModel):
    expires_in_days: int | None = Field(default=None, ge=1)


class InviteOut(BaseModel):
    """New invitation and its one-time claim URL."""

    id: InviteId
    game_id: GameId
    seat_id: SeatId
    url: str
    expires_at: AwareDatetime


class InviteStatusOut(BaseModel):
    """Invitation status without the claim credential."""

    id: InviteId
    seat_id: SeatId
    expires_at: AwareDatetime
    created_at: AwareDatetime
    claimed: bool


class InvitePreviewOut(BaseModel):
    """Public, spoiler-free preview of an invitation."""

    status: InvitePreviewStatus
    expires_at: AwareDatetime
    game_title: str | None = None
    module_title: str | None = None
    seat_name: str | None = None
    seat_summary: str | None = None
    seat_portrait: ImageView | None = None
    hosting_mode: OccupantKind | None = None
    seated_count: int | None = None


def _invite_base_url(request: Request, c: ServerContainer) -> str | None:
    """Select the public address used in an invitation URL."""
    if c.config.access._base_url_explicit:
        return None
    host = request.headers.get("host")
    if host and not is_loopback_name(hostname_of(host)):
        return f"{request.url.scheme}://{host}"
    return None


class ClaimIn(BaseModel):
    display_name: str = Field(min_length=1, max_length=80)


class ClaimOut(BaseModel):
    token: str
    principal: Principal
    game_id: GameId
    seat_id: SeatId


@router.get("/me", operation_id="access_me")
async def me(
    request: Request, c: ServerContainer = Depends(get_container), principal: Principal = Depends(current_principal)
) -> MeOut:
    if principal.is_owner:
        return MeOut(principal=principal, is_guest=False)
    session = getattr(request.state, "session", None)
    game_id: GameId | None = session.game_id if session else None
    seat = await c.repos.seats.for_principal(principal.id)
    return MeOut(principal=principal, is_guest=True, game_id=game_id, seat_id=seat[0].id if seat else None)


@router.post(
    "/games/{game_id}/seats/{seat_id}/invites",
    status_code=201,
    operation_id="access_invite",
    dependencies=[Depends(owner_only)],
)
async def create_invite(
    game_id: GameId,
    seat_id: SeatId,
    body: InviteIn,
    request: Request,
    c: ServerContainer = Depends(get_container),
    invites: InviteService = Depends(invite_service),
) -> InviteOut:
    expires = timedelta(days=body.expires_in_days) if body.expires_in_days else None
    async with write(c):
        invite, url = await invites.create(game_id, seat_id, expires, base_url=_invite_base_url(request, c))
    return InviteOut(
        id=invite.id, game_id=invite.game_id, seat_id=invite.seat_id, url=url, expires_at=invite.expires_at
    )


@router.get(
    "/games/{game_id}/invites",
    operation_id="access_invites",
    dependencies=[Depends(owner_only)],
)
async def list_invites(
    game_id: GameId,
    invites: InviteService = Depends(invite_service),
) -> list[InviteStatusOut]:
    found = await invites.for_game(game_id)
    return [
        InviteStatusOut(
            id=inv.id,
            seat_id=inv.seat_id,
            expires_at=inv.expires_at,
            created_at=inv.created_at,
            claimed=inv.claimed_by is not None,
        )
        for inv in found
    ]


@router.get("/invites/{token}", operation_id="access_invite_preview")
async def preview_invite(
    token: str,
    request: Request,
    response: Response,
    c: ServerContainer = Depends(get_container),
    invites: InviteService = Depends(invite_service),
) -> InvitePreviewOut:
    c.preview_limiter.check(request_limit_key(request))
    response.headers["Cache-Control"] = "no-store"
    async with read(c):
        preview = await invites.preview(token)
    return InvitePreviewOut(
        status=preview.status,
        expires_at=preview.expires_at,
        game_title=preview.game_title,
        module_title=preview.module_title,
        seat_name=preview.seat_name,
        seat_summary=preview.seat_summary,
        seat_portrait=preview.seat_portrait,
        hosting_mode=preview.hosting_mode,
        seated_count=preview.seated_count,
    )


@router.post("/invites/{token}/claim", operation_id="access_claim")
async def claim(
    token: str,
    body: ClaimIn,
    request: Request,
    c: ServerContainer = Depends(get_container),
    invites: InviteService = Depends(invite_service),
) -> ClaimOut:
    c.claim_limiter.check(request_limit_key(request))
    async with write(c):
        result = await invites.claim(token, body.display_name)
    return ClaimOut(token=result.token, principal=result.principal, game_id=result.game_id, seat_id=result.seat_id)


@router.delete(
    "/invites/{invite_id}", status_code=204, operation_id="access_invite_delete", dependencies=[Depends(owner_only)]
)
async def revoke(
    invite_id: InviteId, c: ServerContainer = Depends(get_container), invites: InviteService = Depends(invite_service)
) -> Response:
    async with write(c):
        await invites.revoke(invite_id)
    return Response(status_code=204)
