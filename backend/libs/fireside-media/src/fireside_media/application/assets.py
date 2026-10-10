"""素材生命周期：上传 / 读取 / 内容 / 元数据 / 归档 / 清除（19-media.md §3.2）。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.blobs import BlobRef, BlobStore
from fireside_kernel.clock import Clock
from fireside_kernel.errors import DomainError, ErrorCode, Immutable, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.events import EventCollector, MediaAssetArchived, MediaAssetCreated, MediaAssetUpdated
from fireside_kernel.ids import MediaAssetId, WorldId, new_media_asset_id
from fireside_kernel.paging import Page
from fireside_world.domain.ports import WorldRepository

from fireside_media.application.common import AUTHOR_VIEW, MediaView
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
from fireside_media.domain.ports import AudioProbe, ImageProbe, MediaAssetRepository

if TYPE_CHECKING:
    from fireside_media.application.common import MediaCommonService

logger = logging.getLogger(__name__)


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


def _prepare_image(image_probe: ImageProbe, data: bytes) -> tuple[bytes, str, int, int]:
    """去元数据 + 探测（Pillow，阻塞；在线程里跑）。"""
    clean = image_probe.strip_metadata(data)
    mime, w, h = image_probe.probe(clean)
    return clean, mime, w, h


def _build_variant(blobs: BlobStore, image_probe: ImageProbe, ref: BlobRef, variant: str, px: int) -> tuple[bytes, str]:
    """读原件 → 缩略 → 写派生缓存（文件 IO + Pillow，阻塞；在线程里跑）。"""
    out, mime = image_probe.thumbnail(blobs.read(ref), px)
    blobs.put_derived(ref, variant, out, mime)
    return out, mime


@dataclass(frozen=True, kw_only=True)
class _MetaChanges:
    """部分更新整理后的结果：None = 不改；``clear`` = 要清除的字段。"""

    title: str | None = None
    caption: str | None = None
    license_note: str | None = None
    tags: list[str] | None = None
    role: str | None = None
    clear: list[str] = field(default_factory=list)


def _meta_changes(patch: Mapping[str, object], kind: MediaKind) -> _MetaChanges:
    """把部分更新整理成 (要写的字段, 要清除的字段)；逐字段校验。"""
    title: str | None = None
    texts: dict[str, str] = {}
    tags: list[str] | None = None
    role: str | None = None
    clear: list[str] = []
    if "title" in patch:
        title = str(patch["title"] or "").strip()
        if not title:
            raise ValidationError("标题不能为空")
        title = title[:200]
    for name in ("caption", "license_note"):
        if name not in patch:
            continue
        if patch[name] is None:
            clear.append(name)
        else:
            texts[name] = str(patch[name])
    if "tags" in patch:
        raw = patch["tags"] or ()
        if not isinstance(raw, (list, tuple)):
            raise ValidationError("标签应为列表", {"tags": raw})
        tags = [str(t).strip() for t in raw if str(t).strip()]
    if "role" in patch:
        role = str(patch["role"])
        check_role_for_kind(role, kind)
    return _MetaChanges(
        title=title,
        caption=texts.get("caption"),
        license_note=texts.get("license_note"),
        tags=tags,
        role=role,
        clear=clear,
    )


class MediaAssetService(BaseService):
    """素材生命周期：上传 / 读取 / 内容 / 元数据 / 归档 / 清除。"""

    clock: Clock
    collector: EventCollector
    media_assets: MediaAssetRepository
    worlds: WorldRepository
    blobs: BlobStore
    image_probe: ImageProbe
    audio_probe: AudioProbe
    config: MediaConfig
    media_common_service: MediaCommonService

    async def _check_world(self, world_id: WorldId | None) -> None:
        if world_id is not None and await self.worlds.get(world_id) is None:
            raise NotFound("world", world_id, "世界不存在")

    async def upload_asset(
        self,
        *,
        world_id: WorldId | None,
        data: bytes,
        filename: str | None = None,
        declared_mime: str | None = None,
        role: str | None = None,
        title: str | None = None,
        caption: str | None = None,
        tags: Sequence[str] = (),
        license_note: str | None = None,
    ) -> UploadResult:
        """魔数校验 → 去 EXIF → 探测 → blob.put → 去重（同世界同内容返回既有）→ 建资产。"""
        logger.info(
            "upload_asset world=%s filename=%r size=%d declared=%s", world_id, filename, len(data), declared_mime
        )
        await self._check_world(world_id)
        policy = MediaPolicy(max_upload_bytes=self.config.max_upload_bytes)
        mime = policy.check(data, declared_mime=declared_mime)
        kind = kind_of_mime(mime)
        if role is not None:
            check_role_for_kind(role, kind)
        width = height = duration_ms = None
        if mime in IMAGE_MIMES:
            try:
                data, probed_mime, width, height = await asyncio.to_thread(_prepare_image, self.image_probe, data)
            except DomainError:
                raise
            except Exception as exc:  # 损坏的图像
                logger.warning("image probe failed (%s): %s", mime, exc)
                raise DomainError(ErrorCode.E_MEDIA_UNSUPPORTED, "这张图片无法读取", {"mime": mime}) from exc
            if probed_mime != mime:
                logger.warning("image probe mime %s differs from magic %s", probed_mime, mime)
        else:
            try:
                _, duration_ms = await asyncio.to_thread(self.audio_probe.probe, data)
            except Exception as exc:  # noqa: BLE001 - 时长是尽力而为
                logger.warning("audio probe failed (%s): %s", mime, exc)
        info = await asyncio.to_thread(self.blobs.put, data, mime=mime)
        existing = await self.media_assets.find_by_blob(world_id, info.ref)
        if existing is not None:
            if existing.status == "archived":
                existing = await self.media_assets.update_meta(existing.id, status="active")
                self.collector.collect(MediaAssetUpdated(world_id=world_id, asset_id=existing.id))
                logger.info("upload dedupe hit archived asset=%s → reactivated", existing.id)
            else:
                logger.info("upload dedupe hit asset=%s ref=%s", existing.id, info.ref)
            return UploadResult(asset=existing, created=False)
        now = self.clock.now()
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
        await self.media_assets.add(asset)
        self.collector.collect(MediaAssetCreated(world_id=world_id, asset_id=asset.id))
        logger.info(
            "media asset created id=%s world=%s kind=%s mime=%s ref=%s", asset.id, world_id, kind, mime, info.ref
        )
        return UploadResult(asset=asset, created=True)

    async def get_asset(
        self, asset_id: MediaAssetId, *, view: MediaView = AUTHOR_VIEW, world_id: WorldId | None = None
    ) -> MediaAsset:
        """角色视图下不可见 → ``E_VISIBILITY_DENIED``；可见则返回 ``MediaAssetRestricted`` 形状（去描述快照）。

        ``world_id`` 给出时（世界级接口）资产必须属于该世界，否则 ``E_NOT_FOUND``。
        """
        a = await self.media_common_service.get_asset_or_404(asset_id)
        if world_id is not None and a.world_id != world_id:
            raise NotFound("media", asset_id, "素材不存在")
        if view.restricted:
            await self.media_common_service.require_visible(a, view)
            return a.redacted()
        return a

    async def list_assets(
        self,
        world_id: WorldId | None,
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
            ids = await self.media_common_service.visible_assets(world_id, view)
        page = await self.media_assets.list(
            world_id, kind=kind, role=role, status=status, bound_to=target, q=q, ids=ids, cursor=cursor, limit=limit
        )
        if view.restricted:
            page = Page(items=tuple(a.redacted() for a in page.items), next_cursor=page.next_cursor)
        logger.debug("list_assets world=%s restricted=%s → %d", world_id, view.restricted, len(page.items))
        return page

    async def open_content(
        self, asset_id: MediaAssetId, *, variant: str | None = None, view: MediaView = AUTHOR_VIEW
    ) -> ContentHandle:
        """字节或本地路径；``variant ∈ {thumb, medium}`` 为图像派生（按需生成并缓存，INV-7）。"""
        a = await self.media_common_service.get_asset_or_404(asset_id)
        if view.restricted:
            await self.media_common_service.require_visible(a, view)
        ref = BlobRef(a.blob_ref)
        blobs = self.blobs
        if not await asyncio.to_thread(blobs.exists, ref):
            logger.warning("media content missing asset=%s ref=%s", a.id, a.blob_ref)
            raise DomainError(ErrorCode.E_MEDIA_CONTENT_MISSING, "素材文件找不到了", {"asset_id": a.id})
        if variant is None or variant == "original":
            path = await asyncio.to_thread(blobs.local_path, ref)
            if path is not None:
                return ContentHandle(mime=a.mime, size_bytes=a.size_bytes, etag=a.blob_ref, path=path)
            data = await asyncio.to_thread(blobs.read, ref)
            return ContentHandle(mime=a.mime, size_bytes=a.size_bytes, etag=a.blob_ref, data=data)
        sizes = self.config.variant_px()
        if variant not in sizes:
            raise ValidationError("不支持的变体", {"variant": variant, "allowed": sorted(sizes)})
        if a.kind != "image":
            raise ValidationError("音频没有变体", {"variant": variant, "kind": a.kind})
        cached = await asyncio.to_thread(blobs.open_derived, ref, variant)
        if cached is not None:
            logger.debug("derived cache hit asset=%s variant=%s", a.id, variant)
            return ContentHandle(
                mime="image/webp", size_bytes=len(cached), etag=f"{a.blob_ref}:{variant}", data=cached, variant=variant
            )
        out, mime = await asyncio.to_thread(_build_variant, blobs, self.image_probe, ref, variant, sizes[variant])
        logger.info("derived variant built asset=%s variant=%s bytes=%d", a.id, variant, len(out))
        return ContentHandle(mime=mime, size_bytes=len(out), etag=f"{a.blob_ref}:{variant}", data=out, variant=variant)

    async def update_asset_meta(self, asset_id: MediaAssetId, patch: Mapping[str, object]) -> MediaAsset:
        """只允许 ``title / caption / tags / role / license_note``；动出处或内容 → ``E_IMMUTABLE``。

        ``patch`` 是部分更新（键存在 = 要改，值 None = 清除），形状由 REST 层的请求体决定。
        """
        a = await self.media_common_service.get_asset_or_404(asset_id)
        bad = sorted(set(patch) - MUTABLE_FIELDS)
        if bad:
            logger.warning("update_asset_meta rejected immutable fields asset=%s fields=%s", asset_id, bad)
            raise Immutable("素材的出处与内容一经写下不可改写", {"fields": bad, "asset_id": asset_id})
        c = _meta_changes(patch, a.kind)
        out = await self.media_assets.update_meta(
            asset_id,
            title=c.title,
            caption=c.caption,
            tags=c.tags,
            role=c.role,
            license_note=c.license_note,
            clear=c.clear,
        )
        self.collector.collect(MediaAssetUpdated(world_id=a.world_id, asset_id=asset_id))
        logger.info("media meta updated id=%s fields=%s", asset_id, sorted(patch))
        return out

    async def archive_asset(self, asset_id: MediaAssetId) -> MediaAsset:
        a = await self.media_common_service.get_asset_or_404(asset_id)
        if a.status == "archived":
            logger.info("archive_asset idempotent id=%s", asset_id)
            return a
        out = await self.media_assets.update_meta(asset_id, status="archived")
        self.collector.collect(MediaAssetArchived(world_id=a.world_id, asset_id=asset_id))
        logger.info("media asset archived id=%s", asset_id)
        return out

    async def references(self, asset_id: MediaAssetId) -> References:
        await self.media_common_service.get_asset_or_404(asset_id)
        return await self.media_assets.references(asset_id)

    async def purge_asset(self, asset_id: MediaAssetId) -> None:
        """物理删除记录（不删 blob，gc 负责）。前置：无任何引用，否则 ``E_MEDIA_IN_USE``。"""
        a = await self.media_common_service.get_asset_or_404(asset_id)
        refs = await self.media_assets.references(asset_id)
        if not refs.empty:
            logger.warning("purge_asset blocked id=%s references=%s", asset_id, refs.to_dict())
            raise PreconditionFailed(ErrorCode.E_MEDIA_IN_USE, "这份素材还在被使用", refs.to_dict())
        await self.media_assets.delete(asset_id)
        self.collector.collect(MediaAssetArchived(world_id=a.world_id, asset_id=asset_id))
        logger.info("media asset purged id=%s ref=%s (blob left for gc)", asset_id, a.blob_ref)


__all__ = ["ContentHandle", "MediaAssetService", "UploadResult"]
