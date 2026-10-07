"""素材（30-contracts/01-rest-api.md §14）：上传、读取、绑定、槽位、画风、描述组装、生成作业、清理。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
from fireside_kernel.errors import ErrorCode, PreconditionFailed
from fireside_kernel.ids import (
    ActId,
    BindingId,
    ChannelId,
    EntityId,
    FactId,
    GenerationId,
    MediaAssetId,
    StylePresetId,
    WorldId,
)
from fireside_media import AUTHOR_VIEW, MediaAsset, MediaView, Target, asset_to_dict
from fireside_store import SqlRepositories
from fireside_world.domain.model import Knowledge
from pydantic import BaseModel, Field

from fireside_server.container import Container
from fireside_server.deps import (
    View,
    author_view,
    generation_service,
    get_container,
    media_asset_service,
    media_binding_service,
    media_compose_service,
    media_gc_service,
    read,
    style_preset_service,
    view_dep,
    write,
)
from fireside_server.dto import j
from fireside_server.routers.worlds import KnowledgeIn

if TYPE_CHECKING:
    from fireside_media.application import (
        GenerationService,
        MediaAssetService,
        MediaBindingService,
        MediaComposeService,
        MediaGcService,
        StylePresetService,
    )

logger = logging.getLogger(__name__)
router = APIRouter(tags=["media"])


async def media_view(u: SqlRepositories, view: View) -> MediaView:
    if view.is_author:
        return AUTHOR_VIEW
    act_id = None
    if view.channel_id:
        t = await u.timelines.get(view.channel_id)
        if t and t.canon_branch_id:
            b = await u.branches.get(t.canon_branch_id)
            act_id = b.draft_act_id or b.tip_act_id if b else None
    return MediaView.role(view.entity_id, channel_id=view.channel_id, act_id=act_id)


def asset_out(a: MediaAsset) -> dict[str, Any]:
    return jsonable_encoder(asset_to_dict(a))


class AssetPatch(BaseModel):
    title: str | None = None
    caption: str | None = None
    tags: list[str] | None = None
    role: str | None = None
    license_note: str | None = None


class BindIn(BaseModel):
    asset_id: MediaAssetId
    target: dict[str, str]
    slot: Literal["cover", "scene", "bgm", "ambience", "gallery", "illustration"]
    knowledge: KnowledgeIn | None = None
    sort_order: int = 0


class BindingKnowledgeIn(BaseModel):
    knowledge: KnowledgeIn


class StyleIn(BaseModel):
    name: str
    prompt_prefix: str = ""
    prompt_suffix: str = ""
    negative: str | None = None
    model: str | None = None
    options: dict[str, Any] = Field(default_factory=dict)
    reference_asset_ids: list[MediaAssetId] = Field(default_factory=list)
    is_default: bool = False


class DefaultStyleIn(BaseModel):
    style_preset_id: StylePresetId | None = None


class DraftIn(BaseModel):
    purpose: str
    entity_id: EntityId | None = None
    act_id: ActId | None = None
    text: str | None = None
    style_preset_id: StylePresetId | None = None
    include_fact_ids: list[FactId] = Field(default_factory=list)
    polish: bool = False


class GenerationIn(BaseModel):
    purpose: str
    prompt: dict[str, Any]
    draft: dict[str, Any] | None = None
    style_preset_id: StylePresetId | None = None
    model: str | None = None
    options: dict[str, Any] = Field(default_factory=dict)
    count: int = 1
    bind_to: dict[str, Any] | None = None
    dry_run: bool = False
    title_hint: str | None = None


class GcIn(BaseModel):
    dry_run: bool = True


def _k(k: KnowledgeIn | None) -> Knowledge | None:
    return k.to_knowledge() if k else None


# ------------------------------------------------------------------ 资产
@router.get("/worlds/{world_id}/media", operation_id="media_list")
async def list_media(
    world_id: WorldId,
    kind: str | None = None,
    role: str | None = None,
    bound_to: str | None = None,
    status: str | None = "active",
    q: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
    c: Container = Depends(get_container),
    assets: MediaAssetService = Depends(media_asset_service),
    view: View = Depends(view_dep),
) -> dict[str, Any]:
    async with read(c) as u:
        page = await assets.list_assets(
            world_id,
            kind=kind,
            role=role,
            status=status,
            bound_to=bound_to,
            q=q,
            cursor=cursor,
            limit=limit,
            view=await media_view(u, view),
        )
    return {"items": [asset_out(a) for a in page.items], "next_cursor": page.next_cursor}


async def _upload(
    c: Container,
    assets: MediaAssetService,
    world_id: WorldId | None,
    file: UploadFile,
    role: str | None,
    title: str | None,
    caption: str | None,
    tags: str | None,
    license_note: str | None,
) -> JSONResponse:
    data = await file.read()
    if len(data) > c.config.media.max_upload_mb * 1024 * 1024:
        raise PreconditionFailed(ErrorCode.E_PAYLOAD_TOO_LARGE, "文件太大了")
    async with write(c):
        res = await assets.upload_asset(
            world_id=world_id,
            data=data,
            filename=file.filename,
            declared_mime=file.content_type,
            role=role,
            title=title,
            caption=caption,
            tags=tuple(t for t in (tags or "").split(",") if t.strip()),
            license_note=license_note,
        )
    return JSONResponse({**asset_out(res.asset), "created": res.created}, status_code=201 if res.created else 200)


@router.post("/worlds/{world_id}/media", operation_id="media_upload")
async def upload_world_media(
    world_id: WorldId,
    file: UploadFile = File(...),
    role: str | None = Form(None),
    title: str | None = Form(None),
    caption: str | None = Form(None),
    tags: str | None = Form(None),
    license_note: str | None = Form(None),
    c: Container = Depends(get_container),
    assets: MediaAssetService = Depends(media_asset_service),
    _: View = Depends(author_view),
) -> JSONResponse:
    return await _upload(c, assets, world_id, file, role, title, caption, tags, license_note)


@router.post("/media", operation_id="media_upload_global")
async def upload_global_media(
    file: UploadFile = File(...),
    title: str | None = Form(None),
    c: Container = Depends(get_container),
    assets: MediaAssetService = Depends(media_asset_service),
    _: View = Depends(author_view),
) -> JSONResponse:
    return await _upload(c, assets, None, file, "portrait", title, None, None, None)


@router.get("/media/{asset_id}", operation_id="media_get")
async def get_media(
    asset_id: MediaAssetId,
    c: Container = Depends(get_container),
    assets: MediaAssetService = Depends(media_asset_service),
    view: View = Depends(view_dep),
) -> dict[str, Any]:
    async with read(c) as u:
        return asset_out(await assets.get_asset(asset_id, view=await media_view(u, view)))


@router.patch("/media/{asset_id}", operation_id="media_update")
async def patch_media(
    asset_id: MediaAssetId,
    body: AssetPatch,
    c: Container = Depends(get_container),
    assets: MediaAssetService = Depends(media_asset_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        return asset_out(await assets.update_asset_meta(asset_id, body.model_dump(exclude_unset=True)))


@router.delete("/media/{asset_id}", status_code=204, operation_id="media_delete")
async def delete_media(
    asset_id: MediaAssetId,
    purge: bool = False,
    c: Container = Depends(get_container),
    assets: MediaAssetService = Depends(media_asset_service),
    _: View = Depends(author_view),
) -> Response:
    async with write(c):
        if purge:
            await assets.purge_asset(asset_id)
        else:
            await assets.archive_asset(asset_id)
    return Response(status_code=204)


@router.get("/media/{asset_id}/content", operation_id="media_content")
async def media_content(
    asset_id: MediaAssetId,
    variant: Literal["thumb", "medium"] | None = None,
    c: Container = Depends(get_container),
    assets: MediaAssetService = Depends(media_asset_service),
    view: View = Depends(view_dep),
) -> Response:
    async with read(c) as u:
        h = await assets.open_content(asset_id, variant=variant, view=await media_view(u, view))
    headers = {
        "ETag": f'"{h.etag}"',
        "Cache-Control": "private, max-age=31536000, immutable",
        "Content-Disposition": "inline",
    }
    if h.path is not None:
        return FileResponse(h.path, media_type=h.mime, headers=headers)
    return Response(content=h.data or b"", media_type=h.mime, headers=headers)


@router.get("/media/{asset_id}/references", operation_id="media_references")
async def media_references(
    asset_id: MediaAssetId,
    c: Container = Depends(get_container),
    assets: MediaAssetService = Depends(media_asset_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with read(c):
        return (await assets.references(asset_id)).to_dict()


# ------------------------------------------------------------------ 绑定与槽位
@router.get("/worlds/{world_id}/media/bindings", operation_id="media_bindings")
async def list_bindings(
    world_id: WorldId,
    target: str,
    c: Container = Depends(get_container),
    bindings: MediaBindingService = Depends(media_binding_service),
    view: View = Depends(view_dep),
) -> list[Any]:
    async with read(c) as u:
        return j(await bindings.bindings_for(Target.parse(target), view=await media_view(u, view)))


@router.post("/worlds/{world_id}/media/bindings", status_code=201, operation_id="media_bind")
async def bind(
    world_id: WorldId,
    body: BindIn,
    c: Container = Depends(get_container),
    bindings: MediaBindingService = Depends(media_binding_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        r = await bindings.bind(
            asset_id=body.asset_id,
            target=Target.parse(body.target),
            slot=body.slot,
            knowledge=_k(body.knowledge),
            sort_order=body.sort_order,
        )
    return {**j(r.binding), "replaced": j(r.replaced)}


@router.patch("/media/bindings/{binding_id}/knowledge", operation_id="media_binding_knowledge")
async def binding_knowledge(
    binding_id: BindingId,
    body: BindingKnowledgeIn,
    c: Container = Depends(get_container),
    bindings: MediaBindingService = Depends(media_binding_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        return j(await bindings.patch_binding_knowledge(binding_id, body.knowledge.to_knowledge()))


@router.delete("/media/bindings/{binding_id}", status_code=204, operation_id="media_unbind")
async def unbind(
    binding_id: BindingId,
    c: Container = Depends(get_container),
    bindings: MediaBindingService = Depends(media_binding_service),
    _: View = Depends(author_view),
) -> Response:
    async with write(c):
        await bindings.unbind(binding_id)
    return Response(status_code=204)


@router.get("/channels/{channel_id}/slots", operation_id="media_slots")
async def slots(
    channel_id: ChannelId,
    act: ActId | None = None,
    c: Container = Depends(get_container),
    bindings: MediaBindingService = Depends(media_binding_service),
    view: View = Depends(view_dep),
) -> dict[str, Any]:
    async with read(c) as u:
        mv = await media_view(u, view)
        return j(
            await bindings.resolve_slots(
                channel_id=channel_id, act_id=act, as_entity=None if view.is_author else view.entity_id, view=mv
            )
        )


@router.get("/facts/{fact_id}/illustrations", operation_id="media_illustrations")
async def illustrations(
    fact_id: FactId,
    c: Container = Depends(get_container),
    bindings: MediaBindingService = Depends(media_binding_service),
    view: View = Depends(view_dep),
) -> list[dict[str, Any]]:
    async with read(c) as u:
        return [asset_out(a) for a in await bindings.illustrations(fact_id, view=await media_view(u, view))]


# ------------------------------------------------------------------ 画风
@router.get("/worlds/{world_id}/style-presets", operation_id="media_styles")
async def list_styles(
    world_id: WorldId,
    c: Container = Depends(get_container),
    styles: StylePresetService = Depends(style_preset_service),
    _: View = Depends(author_view),
) -> list[Any]:
    async with read(c):
        return j(await styles.list_style_presets(world_id))


@router.post("/worlds/{world_id}/style-presets", status_code=201, operation_id="media_styles_create")
async def create_style(
    world_id: WorldId,
    body: StyleIn,
    c: Container = Depends(get_container),
    styles: StylePresetService = Depends(style_preset_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        return j(await styles.create_style_preset(world_id, **body.model_dump()))


@router.patch("/style-presets/{preset_id}", operation_id="media_styles_update")
async def update_style(
    preset_id: StylePresetId,
    body: dict[str, Any],
    c: Container = Depends(get_container),
    styles: StylePresetService = Depends(style_preset_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        return j(await styles.update_style_preset(preset_id, body))


@router.delete("/style-presets/{preset_id}", status_code=204, operation_id="media_styles_delete")
async def delete_style(
    preset_id: StylePresetId,
    c: Container = Depends(get_container),
    styles: StylePresetService = Depends(style_preset_service),
    _: View = Depends(author_view),
) -> Response:
    async with write(c):
        await styles.delete_style_preset(preset_id)
    return Response(status_code=204)


@router.put("/worlds/{world_id}/style-presets/default", operation_id="media_styles_default")
async def default_style(
    world_id: WorldId,
    body: DefaultStyleIn,
    c: Container = Depends(get_container),
    styles: StylePresetService = Depends(style_preset_service),
    _: View = Depends(author_view),
) -> dict[str, Any] | None:
    async with write(c):
        await styles.set_default_style(world_id, body.style_preset_id)
        return j(await styles.default_style(world_id))


# ------------------------------------------------------------------ 描述与生成
@router.post("/worlds/{world_id}/media/prompt-draft", operation_id="media_draft")
async def prompt_draft(
    world_id: WorldId,
    body: DraftIn,
    c: Container = Depends(get_container),
    compose: MediaComposeService = Depends(media_compose_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with read(c):
        d = await compose.compose_prompt(
            world_id=world_id,
            purpose=body.purpose,
            entity_id=body.entity_id,
            act_id=body.act_id,
            text=body.text,
            style_preset_id=body.style_preset_id,
            include_fact_ids=tuple(body.include_fact_ids),
            polish=body.polish,
        )
    return j(d)


@router.post("/worlds/{world_id}/media/generations", operation_id="media_generate")
async def generate(
    world_id: WorldId,
    body: GenerationIn,
    c: Container = Depends(get_container),
    generations: GenerationService = Depends(generation_service),
    _: View = Depends(author_view),
) -> Any:  # noqa: ANN401 - 报价 JSON 或 202 JSONResponse；FastAPI 不接受 dict | Response 联合作返回注解
    if body.dry_run:
        async with read(c):
            return j(
                await generations.quote_generation(
                    world_id=world_id,
                    purpose=body.purpose,
                    prompt=body.prompt,
                    options=body.options,
                    count=body.count,
                    style_preset_id=body.style_preset_id,
                    model=body.model,
                )
            )
    async with write(c):
        job = await generations.create_generation(
            world_id=world_id,
            purpose=body.purpose,
            prompt=body.prompt,
            draft=body.draft,
            style_preset_id=body.style_preset_id,
            model=body.model,
            options=body.options,
            count=body.count,
            bind_to=body.bind_to,
            title_hint=body.title_hint,
            generation_enabled=c.config.policy.media_generation_enabled,
        )
    c.submit_generation(job.id)
    return JSONResponse(j(job), status_code=202)


@router.get("/worlds/{world_id}/media/generations", operation_id="media_generations")
async def list_generations(
    world_id: WorldId,
    status: str | None = None,
    cursor: str | None = None,
    limit: int = 50,
    c: Container = Depends(get_container),
    generations: GenerationService = Depends(generation_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with read(c):
        page = await generations.list_generations(world_id, status=status, cursor=cursor, limit=limit)
    return {"items": j(page.items), "next_cursor": page.next_cursor}


@router.get("/media/generations/{job_id}", operation_id="media_generation_get")
async def get_generation(
    job_id: GenerationId,
    c: Container = Depends(get_container),
    generations: GenerationService = Depends(generation_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with read(c):
        return j(await generations.get_generation(job_id))


@router.post("/media/generations/{job_id}/cancel", operation_id="media_generation_cancel")
async def cancel_generation(
    job_id: GenerationId,
    c: Container = Depends(get_container),
    generations: GenerationService = Depends(generation_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        return j(await generations.cancel_generation(job_id))


@router.post("/media/gc", operation_id="media_gc")
async def gc(
    body: GcIn,
    c: Container = Depends(get_container),
    gc_svc: MediaGcService = Depends(media_gc_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        r = await gc_svc.gc_blobs(dry_run=body.dry_run)
    return {"scanned": r.scanned, "orphans": r.orphans, "freed_bytes": r.freed_bytes, "dry_run": r.dry_run}
