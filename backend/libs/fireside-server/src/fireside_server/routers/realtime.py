"""实时连接端点（30-contracts/02-realtime.md）：``/api/v1/ws``，一个浏览器标签页一条。"""

from __future__ import annotations

from fastapi import APIRouter, WebSocket

from fireside_server.container import Container
from fireside_server.realtime import serve

router = APIRouter(tags=["realtime"])


@router.websocket("/ws")
async def realtime(ws: WebSocket) -> None:
    c: Container = ws.app.state.container
    await serve(ws, c)
