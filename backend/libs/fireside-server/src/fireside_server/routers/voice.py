"""声线与稿纸配音（30-contracts/01-rest-api.md §14a，19-media.md §4.9）。

- 声线：作者在世界里给旁白与人物定声音；试听走普通生成接口（``POST /worlds/{id}/media/generations``，purpose=voice）。
- 配音：作者给一条或一批稿纸记录排队配音；后台按剧本逐条执行。角色视图只拿得到自己在受众里的记录的配音（INV-1）。
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import FileResponse, JSONResponse
from fireside_kernel.ids import ActId, ChannelId, EntityId, EventId, MediaAssetId, VoiceProfileId, WorldId
from fireside_media import AUTHOR_VIEW
from pydantic import BaseModel, Field

from fireside_server.container import Container
from fireside_server.deps import (
    View,
    author_view,
    ensure_view_channel,
    get_container,
    media_asset_service,
    read,
    view_dep,
    voice_line_service,
    voice_profile_service,
    write,
)
from fireside_server.dto import j

if TYPE_CHECKING:
    from fireside_media.application import MediaAssetService, VoiceLineService, VoiceProfileService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["voice"])


class VoiceProfileIn(BaseModel):
    entity_id: EntityId | None = None  # 空 = 旁白
    model: str | None = None
    options: dict[str, Any] = Field(default_factory=dict)  # 模型参数（声音 / 语速 / 风格说明……键随模型而变）
    sample_text: str = ""
    sample_asset_id: MediaAssetId | None = None


class VoiceLinesIn(BaseModel):
    event_ids: list[EventId] = Field(default_factory=list, max_length=500)
    act_ids: list[ActId] = Field(default_factory=list, max_length=100)
    mode: Literal["missing", "stale", "all"] = "missing"
    dry_run: bool = False


# ------------------------------------------------------------------ 声线
@router.get("/worlds/{world_id}/voice-profiles", operation_id="voice_profiles")
async def list_voice_profiles(
    world_id: WorldId,
    c: Container = Depends(get_container),
    profiles: VoiceProfileService = Depends(voice_profile_service),
    _: View = Depends(author_view),
) -> list[dict[str, Any]]:
    async with read(c):
        return j(await profiles.list_voice_profiles(world_id))


@router.put("/worlds/{world_id}/voice-profiles", operation_id="voice_profile_save")
async def save_voice_profile(
    world_id: WorldId,
    body: VoiceProfileIn,
    c: Container = Depends(get_container),
    profiles: VoiceProfileService = Depends(voice_profile_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        return j(
            await profiles.save_voice_profile(
                world_id,
                entity_id=body.entity_id,
                model=body.model,
                options=body.options,
                sample_text=body.sample_text,
                sample_asset_id=body.sample_asset_id,
            )
        )


@router.delete("/voice-profiles/{profile_id}", operation_id="voice_profile_delete", status_code=204)
async def delete_voice_profile(
    profile_id: VoiceProfileId,
    c: Container = Depends(get_container),
    profiles: VoiceProfileService = Depends(voice_profile_service),
    _: View = Depends(author_view),
) -> Response:
    async with write(c):
        await profiles.delete_voice_profile(profile_id)
    return Response(status_code=204)


# ------------------------------------------------------------------ 配音
@router.get("/channels/{channel_id}/voice-lines", operation_id="voice_lines")
async def list_voice_lines(
    channel_id: ChannelId,
    act_ids: list[ActId] = Query(default_factory=list, max_length=100),
    c: Container = Depends(get_container),
    lines: VoiceLineService = Depends(voice_line_service),
    view: View = Depends(view_dep),
) -> list[dict[str, Any]]:
    """这些幕里每条可配音记录的配音状态；角色视图只含自己在受众里的记录。"""
    ensure_view_channel(view, channel_id)
    async with read(c):
        out = await lines.list_lines(channel_id, act_ids, as_seat=None if view.is_author else view.seat_id)
    return j(out)


@router.post("/channels/{channel_id}/voice-lines", operation_id="voice_lines_enqueue")
async def enqueue_voice_lines(
    channel_id: ChannelId,
    body: VoiceLinesIn,
    c: Container = Depends(get_container),
    lines: VoiceLineService = Depends(voice_line_service),
    _: View = Depends(author_view),
) -> Any:  # noqa: ANN401 - 报价 JSON 或 202 JSONResponse；FastAPI 不接受 dict | Response 联合作返回注解
    """``dry_run`` 只报价（零模型调用）；否则排队并启动这个剧本的配音任务（202）。"""
    if body.dry_run:
        async with read(c):
            return j(
                await lines.quote_lines(channel_id, event_ids=body.event_ids, act_ids=body.act_ids, mode=body.mode)
            )
    async with write(c):
        result = await lines.enqueue(
            channel_id,
            event_ids=body.event_ids,
            act_ids=body.act_ids,
            mode=body.mode,
            generation_enabled=c.config.policy.media_generation_enabled,
        )
    if result.queued:
        c.submit_voice_lines(channel_id)
    return JSONResponse(j(result), status_code=202)


@router.post("/channels/{channel_id}/voice-lines/cancel", operation_id="voice_lines_cancel")
async def cancel_voice_lines(
    channel_id: ChannelId,
    c: Container = Depends(get_container),
    lines: VoiceLineService = Depends(voice_line_service),
    _: View = Depends(author_view),
) -> dict[str, int]:
    async with write(c):
        return {"cancelled": await lines.cancel_queued(channel_id)}


@router.get("/channels/{channel_id}/voice-lines/{event_id}/audio", operation_id="voice_line_audio")
async def voice_line_audio(
    channel_id: ChannelId,
    event_id: EventId,
    c: Container = Depends(get_container),
    lines: VoiceLineService = Depends(voice_line_service),
    assets: MediaAssetService = Depends(media_asset_service),
    view: View = Depends(view_dep),
) -> Response:
    """一条记录当前的配音。可见性按那条记录的受众快照裁决，与稿纸一致；配音素材本身不挂绑定。"""
    ensure_view_channel(view, channel_id)
    async with read(c):
        asset_id = await lines.audio_for(channel_id, event_id, as_seat=None if view.is_author else view.seat_id)
        h = await assets.open_content(asset_id, variant=None, view=AUTHOR_VIEW)
    headers = {"ETag": f'"{h.etag}"', "Cache-Control": "private, no-cache", "Content-Disposition": "inline"}
    if h.path is not None:
        return FileResponse(h.path, media_type=h.mime, headers=headers)
    return Response(content=h.data or b"", media_type=h.mime, headers=headers)


__all__ = ["router"]
