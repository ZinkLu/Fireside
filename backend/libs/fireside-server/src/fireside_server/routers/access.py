"""访问与视角（30-contracts/01-rest-api.md §12）。"""

from __future__ import annotations

import logging
from typing import Any

import fireside_access as acc
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from fireside_server.container import Container
from fireside_server.deps import View, author_view, get_container, view_dep, write
from fireside_server.dto import j

logger = logging.getLogger(__name__)
router = APIRouter(tags=["access"])


class InviteIn(BaseModel):
    seat_id: str
    expires_in_days: int | None = None


class ClaimIn(BaseModel):
    display_name: str


@router.get("/me", operation_id="access_me")
async def me(request: Request, c: Container = Depends(get_container), view: View = Depends(view_dep)) -> dict[str, Any]:
    principal = getattr(request.state, "principal", None)
    async with write(c) as u:
        principal = principal or await acc.ensure_owner(u)
        vc = await acc.resolve_view(
            u,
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
        "capabilities": sorted(str(x.value if hasattr(x, "value") else x) for x in acc.capabilities(vc)),
    }


@router.post("/channels/{channel_id}/invites", status_code=201, operation_id="access_invite")
async def create_invite(
    channel_id: str, body: InviteIn, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    from datetime import timedelta

    svc = acc.InviteService(c.config.access)
    async with write(c) as u:
        inv, url = await svc.create(
            u, channel_id, body.seat_id, timedelta(days=body.expires_in_days) if body.expires_in_days else None
        )
    return {"invite": j(inv), "url": url}


@router.post("/invites/{token}/claim", operation_id="access_claim")
async def claim(token: str, body: ClaimIn, request: Request, c: Container = Depends(get_container)) -> dict[str, Any]:
    c.claim_limiter.check(request.client.host if request.client else "unknown")
    async with write(c) as u:
        res = await acc.InviteService(c.config.access).claim(u, token, body.display_name)
    return {"token": res.token, "principal": j(res.principal), "session": j(res.session)}


@router.delete("/invites/{invite_id}", status_code=204, operation_id="access_invite_delete")
async def revoke(invite_id: str, c: Container = Depends(get_container), _: View = Depends(author_view)) -> Response:
    async with write(c) as u:
        await acc.InviteService(c.config.access).revoke(u, invite_id)
    return Response(status_code=204)
