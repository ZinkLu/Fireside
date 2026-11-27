"""Media upload, content and reference endpoints."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fireside_kernel.errors import ErrorCode, PreconditionFailed, VisibilityDenied
from pydantic import BaseModel, Field

from fireside.server.container import ServerContainer
from fireside.server.deps import (
    current_principal,
    get_container,
    media_asset_service,
    media_gc_service,
    owner_only,
    read,
    write,
)
from fireside.server.dto import j
from fireside_models.access import Principal
from fireside_models.ids import GameId, MediaAssetId, WorldId
from fireside_models.media import GcReport, MediaAsset, References

if TYPE_CHECKING:
    from fireside.media.service.assets import MediaAssetService
    from fireside.media.service.gc import MediaGcService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["media"])


class MediaPatch(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    caption: str | None = None
    tags: list[str] | None = None
    role: str | None = None
    license_note: str | None = None


def _out(asset: MediaAsset) -> dict[str, Any]:
    """Serialize media metadata for the API."""
    out = j(asset)
    out.pop("blob_ref", None)
    return out


@router.get("/worlds/{world_id}/media", operation_id="media_list", dependencies=[Depends(owner_only)])
async def list_media(
    world_id: WorldId,
    kind: str | None = None,
    role: str | None = None,
    status: str | None = "active",
    q: str | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    cursor: str | None = None,
    c: ServerContainer = Depends(get_container),
    assets: MediaAssetService = Depends(media_asset_service),
) -> dict[str, Any]:
    async with read(c):
        page = await assets.list_assets(world_id, kind=kind, role=role, status=status, q=q, cursor=cursor, limit=limit)
    return {"items": [_out(asset) for asset in page.items], "next_cursor": page.next_cursor}


async def _upload(
    c: ServerContainer,
    assets: MediaAssetService,
    world_id: WorldId | None,
    file: UploadFile,
    role: str | None,
    title: str | None,
) -> JSONResponse:
    data = await file.read(c.config.media.max_upload_bytes + 1)
    if len(data) > c.config.media.max_upload_bytes:
        raise PreconditionFailed(ErrorCode.E_PAYLOAD_TOO_LARGE, "File too large")
    async with write(c):
        result = await assets.upload_asset(
            world_id=world_id,
            data=data,
            filename=file.filename,
            declared_mime=file.content_type,
            role=role,
            title=title,
        )
    return JSONResponse({**_out(result.asset), "created": result.created}, status_code=201 if result.created else 200)


@router.post("/worlds/{world_id}/media", operation_id="media_upload", dependencies=[Depends(owner_only)])
async def upload_world_media(
    world_id: WorldId,
    file: UploadFile = File(...),
    role: str | None = Form(None),
    title: str | None = Form(None),
    c: ServerContainer = Depends(get_container),
    assets: MediaAssetService = Depends(media_asset_service),
) -> JSONResponse:
    return await _upload(c, assets, world_id, file, role, title)


@router.post("/media", operation_id="media_upload_global", dependencies=[Depends(owner_only)])
async def upload_global_media(
    file: UploadFile = File(...),
    role: str = Form("portrait", description="Global assets for profile images"),
    title: str | None = Form(None),
    c: ServerContainer = Depends(get_container),
    assets: MediaAssetService = Depends(media_asset_service),
) -> JSONResponse:
    return await _upload(c, assets, None, file, role, title)


@router.post("/media/gc", operation_id="media_gc", dependencies=[Depends(owner_only)])
async def media_gc(
    dry_run: bool = True, c: ServerContainer = Depends(get_container), gc: MediaGcService = Depends(media_gc_service)
) -> GcReport:
    async with write(c):
        return await gc.gc_blobs(dry_run=dry_run)


@router.get("/media/{asset_id}", operation_id="media_get", dependencies=[Depends(owner_only)])
async def get_media(
    asset_id: MediaAssetId,
    c: ServerContainer = Depends(get_container),
    assets: MediaAssetService = Depends(media_asset_service),
) -> dict[str, Any]:
    async with read(c):
        return _out(await assets.get_asset(asset_id))


@router.patch("/media/{asset_id}", operation_id="media_update", dependencies=[Depends(owner_only)])
async def update_media(
    asset_id: MediaAssetId,
    body: MediaPatch,
    c: ServerContainer = Depends(get_container),
    assets: MediaAssetService = Depends(media_asset_service),
) -> dict[str, Any]:
    async with write(c):
        return _out(await assets.update_asset_meta(asset_id, body.model_dump(exclude_unset=True)))


@router.delete("/media/{asset_id}", status_code=204, operation_id="media_delete", dependencies=[Depends(owner_only)])
async def delete_media(
    asset_id: MediaAssetId,
    purge: bool = False,
    c: ServerContainer = Depends(get_container),
    assets: MediaAssetService = Depends(media_asset_service),
) -> Response:
    async with write(c):
        if purge:
            await assets.purge_asset(asset_id)
        else:
            await assets.archive_asset(asset_id)
    return Response(status_code=204)


async def _may_read(c: ServerContainer, request: Request, principal: Principal, asset_id: MediaAssetId) -> None:
    """Verify that the caller may access the referenced media."""
    if principal.is_owner:
        return
    session = getattr(request.state, "session", None)
    game_id: GameId | None = session.game_id if session else None
    seats = await c.repos.seats.for_game(game_id) if game_id else ()
    wanted = str(asset_id)
    if not any(seat.avatar_ref == wanted for seat in seats):
        raise VisibilityDenied("You cannot view this asset")


@router.get("/media/{asset_id}/content", operation_id="media_content")
async def media_content(
    asset_id: MediaAssetId,
    request: Request,
    variant: Literal["thumb", "medium"] | None = None,
    c: ServerContainer = Depends(get_container),
    assets: MediaAssetService = Depends(media_asset_service),
    principal: Principal = Depends(current_principal),
) -> Response:
    async with read(c):
        await _may_read(c, request, principal, asset_id)
        handle = await assets.open_content(asset_id, variant=variant)
    headers = {
        "ETag": f'"{handle.etag}"',
        "Cache-Control": "private, max-age=31536000, immutable",
        "Content-Disposition": "inline",
    }
    if handle.path is not None:
        return FileResponse(handle.path, media_type=handle.mime, headers=headers)
    return Response(content=handle.data or b"", media_type=handle.mime, headers=headers)


@router.get("/media/{asset_id}/references", operation_id="media_references", dependencies=[Depends(owner_only)])
async def media_references(
    asset_id: MediaAssetId,
    c: ServerContainer = Depends(get_container),
    assets: MediaAssetService = Depends(media_asset_service),
) -> References:
    async with read(c):
        return await assets.references(asset_id)
