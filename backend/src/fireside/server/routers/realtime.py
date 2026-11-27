"""WebSocket transport endpoints."""

from __future__ import annotations

from fastapi import APIRouter, WebSocket

from fireside.server.container import ServerContainer
from fireside.server.realtime import serve

router = APIRouter(tags=["realtime"])


@router.websocket("/ws")
async def realtime(ws: WebSocket) -> None:
    c: ServerContainer = ws.app.state.container
    await serve(ws, c)
