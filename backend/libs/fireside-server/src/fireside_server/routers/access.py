"""访问与视角（30-contracts/01-rest-api.md §12）。"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, Request, Response
from fireside_access import capabilities
from fireside_kernel.ids import ChannelId, InviteId, SeatId
from pydantic import BaseModel

from fireside_server.container import Container
from fireside_server.deps import (
    View,
    author_view,
    get_container,
    invite_service,
    read,
    view_dep,
    view_resolver_service,
    write,
)
from fireside_server.dto import j

if TYPE_CHECKING:
    from fireside_access.application import InviteService, ViewResolverService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["access"])


class InviteIn(BaseModel):
    seat_id: SeatId
    expires_in_days: int | None = None


class ClaimIn(BaseModel):
    display_name: str


@router.get("/me", operation_id="access_me")
async def me(
    request: Request,
    c: Container = Depends(get_container),
    views: ViewResolverService = Depends(view_resolver_service),
    view: View = Depends(view_dep),
) -> dict[str, Any]:
    principal = getattr(request.state, "principal", None)
    if principal is None:
        # 首次访问：创建隐含拥有者需要写事务；此后 /me 全程只读，不再拿写锁。
        async with write(c):
            principal = await views.ensure_owner()
    async with read(c):
        vc = await views.resolve_view(
            principal=principal,
            as_seat=view.seat_id if not view.is_author else None,
            channel_id=view.channel_id,
            session=getattr(request.state, "session", None),
        )
    return {
        "principal": j(principal),
        "view": "author" if view.is_author else "seat",
        "channel_id": view.channel_id,
        "seat_id": view.seat_id,
        "entity_id": view.entity_id,
        "is_guest": view.is_guest,
        "capabilities": sorted(str(x.value if hasattr(x, "value") else x) for x in capabilities(vc)),
    }


@router.post("/channels/{channel_id}/invites", status_code=201, operation_id="access_invite")
async def create_invite(
    channel_id: ChannelId,
    body: InviteIn,
    c: Container = Depends(get_container),
    invites: InviteService = Depends(invite_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        inv, url = await invites.create(
            channel_id, body.seat_id, timedelta(days=body.expires_in_days) if body.expires_in_days else None
        )
    return {"invite": j(inv), "url": url}


@router.post("/invites/{token}/claim", operation_id="access_claim")
async def claim(
    token: str,
    body: ClaimIn,
    request: Request,
    c: Container = Depends(get_container),
    invites: InviteService = Depends(invite_service),
) -> dict[str, Any]:
    c.claim_limiter.check(request.client.host if request.client else "unknown")
    async with write(c):
        res = await invites.claim(token, body.display_name)
    return {"token": res.token, "principal": j(res.principal), "session": j(res.session)}


@router.delete("/invites/{invite_id}", status_code=204, operation_id="access_invite_delete")
async def revoke(
    invite_id: InviteId,
    c: Container = Depends(get_container),
    invites: InviteService = Depends(invite_service),
    _: View = Depends(author_view),
) -> Response:
    async with write(c):
        await invites.revoke(invite_id)
    return Response(status_code=204)
