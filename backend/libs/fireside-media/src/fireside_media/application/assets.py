"""素材生命周期：上传 / 读取 / 内容 / 元数据 / 归档 / 清除（19-media.md §3.2）。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fireside_kernel.blobs import BlobRef, BlobStore
from fireside_kernel.errors import DomainError, ErrorCode, Immutable, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.events import MediaAssetArchived, MediaAssetCreated, MediaAssetUpdated
from fireside_kernel.ids import new_media_asset_id
from fireside_kernel.paging import Page

from fireside_media.application.common import AUTHOR_VIEW, MediaView, get_asset_or_404, require_visible, visible_assets
from fireside_media.config import MediaConfig
from fireside_media.domain.asset import (
    MUTABLE_FIELDS,
    MediaAsset,
    MediaKind,
    MediaProvenance,
    References,
    check_role_for_kind,
    default_role,
    kind_of_mime,
)
from fireside_media.domain.binding import Target
from fireside_media.domain.policy import IMAGE_MIMES, MediaPolicy
from fireside_media.domain.ports import AudioProbe, ImageProbe, MediaRepos

logger = logging.getLogger(__name__)

_DEFAULT_CONFIG = MediaConfig()


@dataclass(frozen=True, kw_only=True)
class UploadResult:
    asset: MediaAsset
    created: bool  # False = 同内容已存在（200 而非 201）


@dataclass(frozen=True, kw_only=True)
class ContentHandle:
    """``OpenContent`` 的结果：本地实现给 ``path``（零拷贝），否则给 ``data``。"""

    mime: str
    size_bytes: int
    etag: str  # = sha256（原件）或 sha256:variant
    path: Path | None = None
    data: bytes | None = None
    variant: str | None = None


def _title_from(filename: str | None) -> str:
    if filename:
        stem = Path(filename).name.rsplit(".", 1)[0].strip()
        if stem:
            return stem[:80]
    return "未命名素材"


async def _check_world(repos: MediaRepos, world_id: str | None) -> None:
    if world_id is not None and await repos.worlds.get(world_id) is None:
        raise NotFound("world", world_id, "世界不存在")


def _prepare_image(image_probe: ImageProbe, data: bytes) -> tuple[bytes, str, int, int]:
    """去元数据 + 探测（Pillow，阻塞；在线程里跑）。"""
    clean = image_probe.strip_metadata(data)
    mime, w, h = image_probe.probe(clean)
    return clean, mime, w, h


async def upload_asset(
    repos: MediaRepos,
    blobs: BlobStore,
    image_probe: ImageProbe,
    audio_probe: AudioProbe | None,
    *,
    world_id: str | None,
    data: bytes,
    filename: str | None = None,
    declared_mime: str | None = None,
    role: str | None = None,
    title: str | None = None,
    caption: str | None = None,
    tags: Sequence[str] = (),
    license_note: str | None = None,
    config: MediaConfig = _DEFAULT_CONFIG,
) -> UploadResult:
    """魔数校验 → 去 EXIF → 探测 → blob.put → 去重（同世界同内容返回既有）→ 建资产。"""
    logger.info("upload_asset world=%s filename=%r size=%d declared=%s", world_id, filename, len(data), declared_mime)
    await _check_world(repos, world_id)
    policy = MediaPolicy(max_upload_bytes=config.max_upload_bytes)
    mime = policy.check(data, declared_mime=declared_mime)
    kind = kind_of_mime(mime)
    if role is not None:
        check_role_for_kind(role, kind)
    width = height = duration_ms = None
    if mime in IMAGE_MIMES:
        try:
            data, probed_mime, width, height = await asyncio.to_thread(_prepare_image, image_probe, data)
        except DomainError:
            raise
        except Exception as exc:  # 损坏的图像
            logger.warning("image probe failed (%s): %s", mime, exc)
            raise DomainError(ErrorCode.E_MEDIA_UNSUPPORTED, "这张图片无法读取", {"mime": mime}) from exc
        if probed_mime != mime:
            logger.warning("image probe mime %s differs from magic %s", probed_mime, mime)
    elif audio_probe is not None:
        try:
            _, duration_ms = await asyncio.to_thread(audio_probe.probe, data)
        except Exception as exc:  # noqa: BLE001 - 时长是尽力而为
            logger.warning("audio probe failed (%s): %s", mime, exc)
    info = await asyncio.to_thread(blobs.put, data, mime=mime)
    existing = await repos.media_assets.find_by_blob(world_id, info.ref)
    if existing is not None:
        if existing.status == "archived":
            existing = await repos.media_assets.update_meta(existing.id, status="active")
            repos.collect(MediaAssetUpdated(world_id=world_id, asset_id=existing.id))
            logger.info("upload dedupe hit archived asset=%s → reactivated", existing.id)
        else:
            logger.info("upload dedupe hit asset=%s ref=%s", existing.id, info.ref)
        return UploadResult(asset=existing, created=False)
    now = repos.clock.now()
    asset = MediaAsset(
        id=new_media_asset_id(),
        world_id=world_id,
        kind=kind,
        role=role or default_role(kind),  # type: ignore[arg-type]
        blob_ref=info.ref,
        mime=mime,
        size_bytes=info.size_bytes,
        width=width,
        height=height,
        duration_ms=duration_ms,
        title=(title or "").strip() or _title_from(filename),
        caption=caption,
        tags=tuple(t.strip() for t in tags if t and t.strip()),
        license_note=license_note,
        provenance=MediaProvenance(kind="uploaded", license_note=license_note),
        status="active",
        created_at=now,
        updated_at=now,
    )
    await repos.media_assets.add(asset)
    repos.collect(MediaAssetCreated(world_id=world_id, asset_id=asset.id))
    logger.info("media asset created id=%s world=%s kind=%s mime=%s ref=%s", asset.id, world_id, kind, mime, info.ref)
    return UploadResult(asset=asset, created=True)


async def get_asset(
    repos: MediaRepos, asset_id: str, *, view: MediaView = AUTHOR_VIEW, world_id: str | None = None
) -> MediaAsset:
    """角色视图下不可见 → ``E_VISIBILITY_DENIED``；可见则返回 ``MediaAssetRestricted`` 形状（去描述快照）。

    ``world_id`` 给出时（世界级接口）资产必须属于该世界，否则 ``E_NOT_FOUND``。
    """
    a = await get_asset_or_404(repos, asset_id)
    if world_id is not None and a.world_id != world_id:
        raise NotFound("media", asset_id, "素材不存在")
    if view.restricted:
        await require_visible(repos, a, view)
        return a.redacted()
    return a


async def list_assets(
    repos: MediaRepos,
    world_id: str | None,
    *,
    kind: str | None = None,
    role: str | None = None,
    status: str | None = "active",
    bound_to: Target | str | None = None,
    q: str | None = None,
    cursor: str | None = None,
    limit: int = 50,
    view: MediaView = AUTHOR_VIEW,
) -> Page[MediaAsset]:
    limit = max(1, min(limit, 200))
    target = Target.parse(bound_to) if bound_to is not None else None
    ids = None
    if view.restricted and world_id is not None:
        ids = await visible_assets(repos, world_id, view)
    page = await repos.media_assets.list(
        world_id, kind=kind, role=role, status=status, bound_to=target, q=q, ids=ids, cursor=cursor, limit=limit
    )
    if view.restricted:
        page = Page(items=[a.redacted() for a in page.items], next_cursor=page.next_cursor)
    logger.debug("list_assets world=%s restricted=%s → %d", world_id, view.restricted, len(page.items))
    return page


async def open_content(
    repos: MediaRepos,
    blobs: BlobStore,
    image_probe: ImageProbe | None,
    asset_id: str,
    *,
    variant: str | None = None,
    view: MediaView = AUTHOR_VIEW,
    config: MediaConfig = _DEFAULT_CONFIG,
) -> ContentHandle:
    """字节或本地路径；``variant ∈ {thumb, medium}`` 为图像派生（按需生成并缓存，INV-7）。"""
    a = await get_asset_or_404(repos, asset_id)
    if view.restricted:
        await require_visible(repos, a, view)
    ref = BlobRef(a.blob_ref)
    if not await asyncio.to_thread(blobs.exists, ref):
        logger.warning("media content missing asset=%s ref=%s", a.id, a.blob_ref)
        raise DomainError(ErrorCode.E_MEDIA_CONTENT_MISSING, "素材文件找不到了", {"asset_id": a.id})
    if variant is None or variant == "original":
        path = await asyncio.to_thread(blobs.local_path, ref)
        if path is not None:
            return ContentHandle(mime=a.mime, size_bytes=a.size_bytes, etag=a.blob_ref, path=path)
        data = await asyncio.to_thread(blobs.read, ref)
        return ContentHandle(mime=a.mime, size_bytes=a.size_bytes, etag=a.blob_ref, data=data)
    sizes = config.variant_px()
    if variant not in sizes:
        raise ValidationError("不支持的变体", {"variant": variant, "allowed": sorted(sizes)})
    if a.kind != "image":
        raise ValidationError("音频没有变体", {"variant": variant, "kind": a.kind})
    if image_probe is None:
        raise ValidationError("缺少图像探测器，无法生成变体", {"variant": variant})
    cached = await asyncio.to_thread(blobs.open_derived, ref, variant)
    if cached is not None:
        logger.debug("derived cache hit asset=%s variant=%s", a.id, variant)
        return ContentHandle(
            mime="image/webp", size_bytes=len(cached), etag=f"{a.blob_ref}:{variant}", data=cached, variant=variant
        )
    out, mime = await asyncio.to_thread(_build_variant, blobs, image_probe, ref, variant, sizes[variant])
    logger.info("derived variant built asset=%s variant=%s bytes=%d", a.id, variant, len(out))
    return ContentHandle(mime=mime, size_bytes=len(out), etag=f"{a.blob_ref}:{variant}", data=out, variant=variant)


def _build_variant(blobs: BlobStore, image_probe: ImageProbe, ref: BlobRef, variant: str, px: int) -> tuple[bytes, str]:
    """读原件 → 缩略 → 写派生缓存（文件 IO + Pillow，阻塞；在线程里跑）。"""
    out, mime = image_probe.thumbnail(blobs.read(ref), px)
    blobs.put_derived(ref, variant, out, mime)
    return out, mime


def _meta_changes(patch: Mapping[str, Any], kind: MediaKind) -> tuple[dict[str, Any], list[str]]:
    """把部分更新整理成 (要写的字段, 要清除的字段)；逐字段校验。"""
    kw: dict[str, Any] = {}
    clear: list[str] = []
    if "title" in patch:
        title = str(patch["title"] or "").strip()
        if not title:
            raise ValidationError("标题不能为空")
        kw["title"] = title[:200]
    for name in ("caption", "license_note"):
        if name not in patch:
            continue
        if patch[name] is None:
            clear.append(name)
        else:
            kw[name] = str(patch[name])
    if "tags" in patch:
        tags = patch["tags"] or []
        if not isinstance(tags, (list, tuple)):
            raise ValidationError("标签应为列表", {"tags": tags})
        kw["tags"] = [str(t).strip() for t in tags if str(t).strip()]
    if "role" in patch:
        check_role_for_kind(str(patch["role"]), kind)
        kw["role"] = patch["role"]
    return kw, clear


async def update_asset_meta(repos: MediaRepos, asset_id: str, patch: Mapping[str, Any]) -> MediaAsset:
    """只允许 ``title / caption / tags / role / license_note``；动出处或内容 → ``E_IMMUTABLE``。

    ``patch`` 是部分更新（键存在 = 要改，值 None = 清除），形状由 REST 层的请求体决定。
    """
    a = await get_asset_or_404(repos, asset_id)
    bad = sorted(set(patch) - MUTABLE_FIELDS)
    if bad:
        logger.warning("update_asset_meta rejected immutable fields asset=%s fields=%s", asset_id, bad)
        raise Immutable("素材的出处与内容一经写下不可改写", {"fields": bad, "asset_id": asset_id})
    kw, clear = _meta_changes(patch, a.kind)
    out = await repos.media_assets.update_meta(asset_id, clear=clear, **kw)
    repos.collect(MediaAssetUpdated(world_id=a.world_id, asset_id=asset_id))
    logger.info("media meta updated id=%s fields=%s", asset_id, sorted(patch))
    return out


async def archive_asset(repos: MediaRepos, asset_id: str) -> MediaAsset:
    a = await get_asset_or_404(repos, asset_id)
    if a.status == "archived":
        logger.info("archive_asset idempotent id=%s", asset_id)
        return a
    out = await repos.media_assets.update_meta(asset_id, status="archived")
    repos.collect(MediaAssetArchived(world_id=a.world_id, asset_id=asset_id))
    logger.info("media asset archived id=%s", asset_id)
    return out


async def references(repos: MediaRepos, asset_id: str) -> References:
    await get_asset_or_404(repos, asset_id)
    return await repos.media_assets.references(asset_id)


async def purge_asset(repos: MediaRepos, asset_id: str) -> None:
    """物理删除记录（不删 blob，gc 负责）。前置：无任何引用，否则 ``E_MEDIA_IN_USE``。"""
    a = await get_asset_or_404(repos, asset_id)
    refs = await repos.media_assets.references(asset_id)
    if not refs.empty:
        logger.warning("purge_asset blocked id=%s references=%s", asset_id, refs.to_dict())
        raise PreconditionFailed(ErrorCode.E_MEDIA_IN_USE, "这份素材还在被使用", refs.to_dict())
    await repos.media_assets.delete(asset_id)
    repos.collect(MediaAssetArchived(world_id=a.world_id, asset_id=asset_id))
    logger.info("media asset purged id=%s ref=%s (blob left for gc)", asset_id, a.blob_ref)


__all__ = [
    "ContentHandle",
    "UploadResult",
    "archive_asset",
    "get_asset",
    "list_assets",
    "open_content",
    "purge_asset",
    "references",
    "update_asset_meta",
    "upload_asset",
]
