"""素材（30-contracts/01-rest-api.md §14）：上传、读取、绑定、槽位、画风、描述组装、生成作业、清理。"""

from __future__ import annotations

import logging
from typing import Any, Literal

import fireside_media as med
from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
from fireside_kernel.errors import ErrorCode, PreconditionFailed
from fireside_world.domain.model import Knowledge
from pydantic import BaseModel, Field

from fireside_server.container import Container
from fireside_server.deps import View, author_view, get_container, read, view_dep, write
from fireside_server.dto import j
from fireside_server.routers.worlds import KnowledgeIn

logger = logging.getLogger(__name__)
router = APIRouter(tags=["media"])


async def media_view(u: Any, view: View) -> Any:
    if view.is_author:
        return med.AUTHOR_VIEW
    act_id = None
    if view.channel_id:
        t = await u.timelines.get(view.channel_id)
        if t and t.canon_branch_id:
            b = await u.branches.get(t.canon_branch_id)
            act_id = b.draft_act_id or b.tip_act_id if b else None
    return med.MediaView.role(view.entity_id, channel_id=view.channel_id, act_id=act_id)


def asset_out(a: Any) -> dict[str, Any]:
    return jsonable_encoder(med.asset_to_dict(a))


class AssetPatch(BaseModel):
    title: str | None = None
    caption: str | None = None
    tags: list[str] | None = None
    role: str | None = None
    license_note: str | None = None


class BindIn(BaseModel):
    asset_id: str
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
    reference_asset_ids: list[str] = Field(default_factory=list)
    is_default: bool = False


class DefaultStyleIn(BaseModel):
    style_preset_id: str | None = None


class DraftIn(BaseModel):
    purpose: str
    entity_id: str | None = None
    act_id: str | None = None
    text: str | None = None
    style_preset_id: str | None = None
    include_fact_ids: list[str] = Field(default_factory=list)
    polish: bool = False


class GenerationIn(BaseModel):
    purpose: str
    prompt: dict[str, Any]
    draft: dict[str, Any] | None = None
    style_preset_id: str | None = None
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
    world_id: str,
    kind: str | None = None,
    role: str | None = None,
    bound_to: str | None = None,
    status: str | None = "active",
    q: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
    c: Container = Depends(get_container),
    view: View = Depends(view_dep),
) -> dict[str, Any]:
    async with read(c) as u:
        page = await med.list_assets(
            u,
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
    c: Any,
    world_id: str | None,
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
    async with write(c) as u:
        res = await med.upload_asset(
            u,
            c.blobs,
            c.image_probe,
            c.audio_probe,
            world_id=world_id,
            data=data,
            filename=file.filename,
            declared_mime=file.content_type,
            role=role,
            title=title,
            caption=caption,
            tags=tuple(t for t in (tags or "").split(",") if t.strip()),
            license_note=license_note,
            config=c.config.media,
        )
    return JSONResponse({**asset_out(res.asset), "created": res.created}, status_code=201 if res.created else 200)


@router.post("/worlds/{world_id}/media", operation_id="media_upload")
async def upload_world_media(
    world_id: str,
    file: UploadFile = File(...),
    role: str | None = Form(None),
    title: str | None = Form(None),
    caption: str | None = Form(None),
    tags: str | None = Form(None),
    license_note: str | None = Form(None),
    c: Container = Depends(get_container),
    _: View = Depends(author_view),
) -> JSONResponse:
    return await _upload(c, world_id, file, role, title, caption, tags, license_note)


@router.post("/media", operation_id="media_upload_global")
async def upload_global_media(
    file: UploadFile = File(...),
    title: str | None = Form(None),
    c: Container = Depends(get_container),
    _: View = Depends(author_view),
) -> JSONResponse:
    return await _upload(c, None, file, "portrait", title, None, None, None)


@router.get("/media/{asset_id}", operation_id="media_get")
async def get_media(
    asset_id: str, c: Container = Depends(get_container), view: View = Depends(view_dep)
) -> dict[str, Any]:
    async with read(c) as u:
        return asset_out(await med.get_asset(u, asset_id, view=await media_view(u, view)))


@router.patch("/media/{asset_id}", operation_id="media_update")
async def patch_media(
    asset_id: str, body: AssetPatch, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    async with write(c) as u:
        return asset_out(await med.update_asset_meta(u, asset_id, body.model_dump(exclude_unset=True)))


@router.delete("/media/{asset_id}", status_code=204, operation_id="media_delete")
async def delete_media(
    asset_id: str, purge: bool = False, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> Response:
    async with write(c) as u:
        if purge:
            await med.purge_asset(u, asset_id)
        else:
            await med.archive_asset(u, asset_id)
    return Response(status_code=204)


@router.get("/media/{asset_id}/content", operation_id="media_content")
async def media_content(
    asset_id: str,
    variant: Literal["thumb", "medium"] | None = None,
    c: Container = Depends(get_container),
    view: View = Depends(view_dep),
) -> Response:
    async with read(c) as u:
        h = await med.open_content(
            u, c.blobs, c.image_probe, asset_id, variant=variant, view=await media_view(u, view), config=c.config.media
        )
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
    asset_id: str, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    async with read(c) as u:
        return (await med.references(u, asset_id)).to_dict()


# ------------------------------------------------------------------ 绑定与槽位
@router.get("/worlds/{world_id}/media/bindings", operation_id="media_bindings")
async def list_bindings(
    world_id: str, target: str, c: Container = Depends(get_container), view: View = Depends(view_dep)
) -> list[Any]:
    async with read(c) as u:
        return j(await med.bindings_for(u, med.Target.parse(target), view=await media_view(u, view)))


@router.post("/worlds/{world_id}/media/bindings", status_code=201, operation_id="media_bind")
async def bind(
    world_id: str, body: BindIn, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    async with write(c) as u:
        r = await med.bind(
            u,
            asset_id=body.asset_id,
            target=med.Target.parse(body.target),
            slot=body.slot,
            knowledge=_k(body.knowledge),
            sort_order=body.sort_order,
        )
    return {**j(r.binding), "replaced": j(r.replaced)}


@router.patch("/media/bindings/{binding_id}/knowledge", operation_id="media_binding_knowledge")
async def binding_knowledge(
    binding_id: str, body: BindingKnowledgeIn, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> Any:
    async with write(c) as u:
        return j(await med.patch_binding_knowledge(u, binding_id, body.knowledge.to_knowledge()))


@router.delete("/media/bindings/{binding_id}", status_code=204, operation_id="media_unbind")
async def unbind(binding_id: str, c: Container = Depends(get_container), _: View = Depends(author_view)) -> Response:
    async with write(c) as u:
        await med.unbind(u, binding_id)
    return Response(status_code=204)


@router.get("/channels/{channel_id}/slots", operation_id="media_slots")
async def slots(
    channel_id: str, act: str | None = None, c: Container = Depends(get_container), view: View = Depends(view_dep)
) -> Any:
    async with read(c) as u:
        mv = await media_view(u, view)
        return j(
            await med.resolve_slots(
                u, channel_id=channel_id, act_id=act, as_entity=None if view.is_author else view.entity_id, view=mv
            )
        )


@router.get("/facts/{fact_id}/illustrations", operation_id="media_illustrations")
async def illustrations(
    fact_id: str, c: Container = Depends(get_container), view: View = Depends(view_dep)
) -> list[dict[str, Any]]:
    async with read(c) as u:
        return [asset_out(a) for a in await med.illustrations(u, fact_id, view=await media_view(u, view))]


# ------------------------------------------------------------------ 画风
@router.get("/worlds/{world_id}/style-presets", operation_id="media_styles")
async def list_styles(
    world_id: str, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> list[Any]:
    async with read(c) as u:
        return j(await med.list_style_presets(u, world_id))


@router.post("/worlds/{world_id}/style-presets", status_code=201, operation_id="media_styles_create")
async def create_style(
    world_id: str, body: StyleIn, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> Any:
    async with write(c) as u:
        return j(await med.create_style_preset(u, world_id, **body.model_dump()))


@router.patch("/style-presets/{preset_id}", operation_id="media_styles_update")
async def update_style(
    preset_id: str, body: dict[str, Any], c: Container = Depends(get_container), _: View = Depends(author_view)
) -> Any:
    async with write(c) as u:
        return j(await med.update_style_preset(u, preset_id, body))


@router.delete("/style-presets/{preset_id}", status_code=204, operation_id="media_styles_delete")
async def delete_style(
    preset_id: str, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> Response:
    async with write(c) as u:
        await med.delete_style_preset(u, preset_id)
    return Response(status_code=204)


@router.put("/worlds/{world_id}/style-presets/default", operation_id="media_styles_default")
async def default_style(
    world_id: str, body: DefaultStyleIn, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> Any:
    async with write(c) as u:
        await med.set_default_style(u, world_id, body.style_preset_id)
        return j(await med.default_style(u, world_id))


# ------------------------------------------------------------------ 描述与生成
@router.post("/worlds/{world_id}/media/prompt-draft", operation_id="media_draft")
async def prompt_draft(
    world_id: str, body: DraftIn, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> Any:
    async with read(c) as u:
        d = await med.compose_prompt(
            u,
            world_id=world_id,
            purpose=body.purpose,
            entity_id=body.entity_id,
            act_id=body.act_id,
            text=body.text,
            style_preset_id=body.style_preset_id,
            include_fact_ids=tuple(body.include_fact_ids),
            polish=body.polish,
            gateway=c.gateway if body.polish else None,
            config=c.config.media,
        )
    return j(d)


@router.post("/worlds/{world_id}/media/generations", operation_id="media_generate")
async def generate(
    world_id: str, body: GenerationIn, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> Any:
    if body.dry_run:
        async with read(c) as u:
            return j(
                await med.quote_generation(
                    u,
                    c.media_gateway,
                    world_id=world_id,
                    purpose=body.purpose,
                    options=body.options,
                    count=body.count,
                    style_preset_id=body.style_preset_id,
                    model=body.model,
                )
            )
    async with write(c) as u:
        job = await med.create_generation(
            u,
            c.media_gateway,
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
            config=c.config.media,
            generation_enabled=c.config.policy.media_generation_enabled,
        )
    c.submit_generation(job.id)
    return JSONResponse(j(job), status_code=202)


@router.get("/worlds/{world_id}/media/generations", operation_id="media_generations")
async def list_generations(
    world_id: str,
    status: str | None = None,
    cursor: str | None = None,
    limit: int = 50,
    c: Container = Depends(get_container),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with read(c) as u:
        page = await med.list_generations(u, world_id, status=status, cursor=cursor, limit=limit)
    return {"items": j(page.items), "next_cursor": page.next_cursor}


@router.get("/media/generations/{job_id}", operation_id="media_generation_get")
async def get_generation(job_id: str, c: Container = Depends(get_container), _: View = Depends(author_view)) -> Any:
    async with read(c) as u:
        return j(await med.get_generation(u, job_id))


@router.post("/media/generations/{job_id}/cancel", operation_id="media_generation_cancel")
async def cancel_generation(job_id: str, c: Container = Depends(get_container), _: View = Depends(author_view)) -> Any:
    async with write(c) as u:
        return j(await med.cancel_generation(u, job_id))


@router.post("/media/gc", operation_id="media_gc")
async def gc(body: GcIn, c: Container = Depends(get_container), _: View = Depends(author_view)) -> Any:
    async with write(c) as u:
        r = await med.gc_blobs(u, c.blobs, dry_run=body.dry_run)
    return {"scanned": r.scanned, "orphans": r.orphans, "freed_bytes": r.freed_bytes, "dry_run": r.dry_run}
