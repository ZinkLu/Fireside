"""SSE 端点（30-contracts/02-sse-events.md）。角色视图在连接建立时裁决一次视角，之后逐帧过滤。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Header
from fastapi.responses import StreamingResponse
from fireside_kernel.ids import ChannelId, EventId, WorldId

from fireside_server.container import Container
from fireside_server.deps import View, ensure_view_channel, get_container, view_dep
from fireside_server.sse import Viewer

logger = logging.getLogger(__name__)
router = APIRouter(tags=["channels"])

_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"}


@router.get("/channels/{channel_id}/stream", operation_id="channels_stream")
async def channel_stream(
    channel_id: ChannelId,
    c: Container = Depends(get_container),
    view: View = Depends(view_dep),
    last_event_id: EventId | None = Header(default=None),
) -> StreamingResponse:
    ensure_view_channel(view, channel_id)
    viewer = Viewer(is_author=view.is_author, seat_id=view.seat_id, entity_id=view.entity_id)
    gen = c.broadcaster.subscribe(("channel", channel_id), viewer, last_event_id)
    return StreamingResponse(gen, media_type="text/event-stream", headers=_HEADERS)


@router.get("/worlds/{world_id}/stream", operation_id="worlds_stream")
async def world_stream(
    world_id: WorldId,
    c: Container = Depends(get_container),
    view: View = Depends(view_dep),
    last_event_id: EventId | None = Header(default=None),
) -> StreamingResponse:
    viewer = Viewer(is_author=view.is_author, seat_id=view.seat_id, entity_id=view.entity_id)
    gen = c.broadcaster.subscribe(("world", world_id), viewer, last_event_id)
    return StreamingResponse(gen, media_type="text/event-stream", headers=_HEADERS)
