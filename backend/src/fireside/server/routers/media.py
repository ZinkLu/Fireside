"""Media upload, content, image rendition and reference endpoints."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fireside_kernel.errors import ErrorCode, PreconditionFailed, VisibilityDenied
from pydantic import BaseModel, Field

from fireside.media.variants import image_view
from fireside.models.access import Principal
from fireside.models.ids import GameId, MediaAssetId, WorldId
from fireside.models.media import FaceFocus, GcReport, MediaAsset, References
from fireside.models.play import Seat
from fireside.server.container import ServerContainer
from fireside.server.deps import (
    current_principal,
    get_container,
    media_asset_service,
    media_gc_service,
    media_image_service,
    owner_only,
    read,
    seat_of,
    write,
)
from fireside.server.dto import j

if TYPE_CHECKING:
    from fireside.media.service.assets import MediaAssetService
    from fireside.media.service.gc import MediaGcService
    from fireside.media.service.images import MediaImageService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["media"])

#: Path prefix of the image renditions, which are served without credentials.
IMAGE_PATH = "/media/img/"
#: Renditions are addressed by content digest and variant name, so a response never changes. They need no
#: credentials, so shared caches such as proxies and CDNs may keep them too.
IMAGE_CACHE_CONTROL = "public, max-age=31536000, immutable"
#: The content route needs credentials. Its responses never change either, but only the requesting browser may keep
#: them: a shared cache would hand an owner's original or a guest's portrait to anyone behind the same proxy.
CONTENT_CACHE_CONTROL = "private, max-age=31536000, immutable"


class MediaPatch(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    caption: str | None = None
    tags: list[str] | None = None
    role: str | None = None
    license_note: str | None = None
    focus: FaceFocus | None = Field(
        default=None, description="Face box in the pixels of the original; null restores the default box"
    )


def _out(asset: MediaAsset) -> dict[str, Any]:
    """Serialize media metadata for the owner: the content digest is the image key, never a storage location."""
    out = j(asset)
    out["key"] = out.pop("blob_ref")
    out["image"] = j(image_view(asset))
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


def _lists(viewer: Seat, seat: Seat) -> bool:
    """Whether the viewer's table lists the seat: the known seats of GameService.view."""
    return viewer.role == "gm" or seat.role == "gm" or seat.id == viewer.id or (viewer.on_scene and seat.on_scene)


async def _may_read(c: ServerContainer, request: Request, principal: Principal, asset_id: MediaAssetId) -> None:
    """Let a guest read only the portrait of a seat that their own table lists.

    This is an interim rule while the Story Table still loads seat portraits through this route; once it reads
    renditions by digest (#91), the route serves the owner only.
    """
    if principal.is_owner:
        return
    session = getattr(request.state, "session", None)
    game_id: GameId | None = session.game_id if session else None
    if game_id is None:
        raise VisibilityDenied("You cannot view this asset")
    viewer = await seat_of(c, principal, game_id)
    wanted = str(asset_id)
    seats = await c.repos.seats.for_game(game_id)
    if viewer is None or not any(seat.avatar_ref == wanted and _lists(viewer, seat) for seat in seats):
        raise VisibilityDenied("You cannot view this asset")


def _content_headers(etag: str) -> dict[str, str]:
    return {"ETag": f'"{etag}"', "Cache-Control": CONTENT_CACHE_CONTROL, "Content-Disposition": "inline"}


@router.get("/media/{asset_id}/content", operation_id="media_content")
async def media_content(
    asset_id: MediaAssetId,
    request: Request,
    variant: Literal["thumb", "medium"] | None = Query(
        default=None, description="A fixed WebP rendition for Story Table portraits; omit it for the original"
    ),
    c: ServerContainer = Depends(get_container),
    assets: MediaAssetService = Depends(media_asset_service),
    images: MediaImageService = Depends(media_image_service),
    principal: Principal = Depends(current_principal),
) -> Response:
    """Download the stored original with credentials, or a fixed rendition of a Story Table portrait."""
    if variant is not None:
        # Interim path until the Story Table reads ImageView renditions by digest: seat portraits are still named by
        # asset id, so they load the fixed renditions here, from the same derived store and single-flight encoder
        # as the digest addresses. #91 removes this branch together with _may_read.
        async with read(c):
            await _may_read(c, request, principal, asset_id)
            key, spec = await images.resolve_asset(asset_id, variant)
        data = await images.render(key, spec)
        return Response(content=data, media_type="image/webp", headers=_content_headers(f"{key}:{spec.name}"))
    async with read(c):
        await _may_read(c, request, principal, asset_id)
        handle = await assets.open_content(asset_id)
    headers = _content_headers(handle.etag)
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


def _etag_matches(header: str | None, etag: str) -> bool:
    """Compare If-None-Match with an entity tag using the weak comparison that GET requires."""
    if not header:
        return False
    return any(tag == "*" or tag.removeprefix("W/") == etag for tag in (t.strip() for t in header.split(",")))


@router.get(
    IMAGE_PATH + "{key}/{variant}.webp",
    operation_id="media_image",
    response_class=Response,
    responses={
        200: {"content": {"image/webp": {}}, "description": "The WebP rendition"},
        304: {"description": "The client already holds this rendition"},
    },
)
async def media_image(
    key: str,
    variant: str,
    request: Request,
    c: ServerContainer = Depends(get_container),
    images: MediaImageService = Depends(media_image_service),
) -> Response:
    """Serve a fixed WebP rendition of an image by content digest, without credentials.

    The digest acts as the capability: it leaves the server only in owner media payloads and in payloads filtered
    for their audience. Variants are thumb, medium, wide and face-{x}-{y}-{s}, where the face box must be the
    image's current or default box. Originals are never served here.
    """
    async with read(c):
        spec = await images.resolve(key, variant)
    headers = {
        "ETag": f'"{key}:{spec.name}"',
        "Cache-Control": IMAGE_CACHE_CONTROL,
        "X-Content-Type-Options": "nosniff",
    }
    if _etag_matches(request.headers.get("if-none-match"), headers["ETag"]):
        return Response(status_code=304, headers=headers)
    data = await images.render(key, spec)
    return Response(content=data, media_type="image/webp", headers=headers)
