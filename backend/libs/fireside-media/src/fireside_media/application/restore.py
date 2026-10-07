"""导入还原素材（CONVENTIONS §5.7，30-contracts/03 §7）。

出处随文件走：新资产 ``provenance.kind = imported``、``origin = 原出处``（不可洗白）；绑定按 ``id_remap``
重映射到新世界的目标，映射不到的绑定跳过。在导入的写事务里调用（不调模型）；文件 IO 在线程里。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Mapping
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.blobs import BlobRef, BlobStore
from fireside_kernel.clock import Clock
from fireside_kernel.errors import DomainError
from fireside_kernel.events import EventCollector, MediaAssetCreated
from fireside_kernel.ids import EntityId, ImportId, MediaAssetId, WorldId, new_media_asset_id
from fireside_world.domain.model import Knowledge

from fireside_media.domain.asset import MEDIA_ROLES, MediaAsset, MediaProvenance, MediaRole, kind_of_mime
from fireside_media.domain.policy import looks_like_markup, sniff_mime
from fireside_media.domain.ports import MediaAssetRepository, MediaBindingRepository
from fireside_media.domain.transfer import ExportAsset, ExportBinding

if TYPE_CHECKING:
    from fireside_media.application.bindings import MediaBindingService

logger = logging.getLogger(__name__)


async def _bytes_for(blobs: BlobStore, entry: ExportAsset, data: bytes | None) -> bytes | None:
    if data is not None:
        return data
    sha = entry.sha256
    if sha and await asyncio.to_thread(blobs.exists, BlobRef(sha)):
        logger.info("restore asset=%s: bytes absent in bundle but blob %s exists locally", entry.id, sha)
        return await asyncio.to_thread(blobs.read, BlobRef(sha))
    logger.warning("restore asset=%s skipped: bytes missing (sha=%s)", entry.id, sha or None)
    return None


def _check_bytes(entry: ExportAsset, data: bytes) -> str | None:
    """摘要 / 标记语言 / 魔数校验；通过返回 mime。"""
    actual = hashlib.sha256(data).hexdigest()
    if entry.sha256 and actual != entry.sha256:
        logger.warning(
            "restore asset=%s skipped: sha256 mismatch (manifest %s, actual %s)", entry.id, entry.sha256, actual
        )
        return None
    if looks_like_markup(data):
        logger.warning("restore asset=%s skipped: markup content", entry.id)
        return None
    mime = sniff_mime(data)
    if mime is None:
        logger.warning("restore asset=%s skipped: unsupported bytes (manifest mime %s)", entry.id, entry.mime)
    return mime


def _remap_knowledge(b: ExportBinding, id_remap: Mapping[str, str]) -> Knowledge | None:
    if b.target_kind == "fact" or b.knowledge is None:
        return None
    known_by = tuple(EntityId(id_remap[e]) for e in b.knowledge.known_by if e in id_remap)
    if b.knowledge.scope == "secret" and not known_by:
        logger.info("restore binding knowledge lost all known_by after remap; keeping secret with none")
    return Knowledge(scope=b.knowledge.scope, known_by=known_by)


class MediaRestoreService(BaseService):
    """导入还原素材：出处随文件走（不可洗白），绑定按 ``id_remap`` 重映射。"""

    clock: Clock
    collector: EventCollector
    media_assets: MediaAssetRepository
    media_bindings: MediaBindingRepository
    blobs: BlobStore
    media_binding_service: MediaBindingService

    async def restore_imported_asset(
        self,
        world_id: WorldId,
        asset: ExportAsset | Mapping[str, object],
        data: bytes | None,
        *,
        import_job_id: ImportId,
        id_remap: Mapping[str, str],
    ) -> MediaAssetId | None:
        """还原一条导出清单中的素材；返回新（或去重命中的既有）资产 id，缺字节 / 不合规时返回 None。

        ``asset`` 是 ``ExportAsset``，或交换文档里的原始 JSON 对象（导入端读到的形状，经 ``ExportAsset.from_document``
        解析）。
        """
        entry = asset if isinstance(asset, ExportAsset) else ExportAsset.from_document(asset)
        raw = await _bytes_for(self.blobs, entry, data)
        if raw is None:
            return None
        mime = _check_bytes(entry, raw)
        if mime is None:
            return None
        info = await asyncio.to_thread(self.blobs.put, raw, mime=mime)
        existing = await self.media_assets.find_by_blob(world_id, info.ref)
        if existing is not None:
            new_id = existing.id
            logger.info("restore asset=%s dedupe hit existing=%s", entry.id, new_id)
        else:
            role: MediaRole = entry.role if entry.role in MEDIA_ROLES else "other"  # type: ignore[assignment] - 已校验
            now = self.clock.now()
            origin: MediaProvenance | None = entry.provenance.to_provenance() if entry.provenance else None
            a = MediaAsset(
                id=new_media_asset_id(),
                world_id=world_id,
                kind=kind_of_mime(mime),
                role=role,
                blob_ref=info.ref,
                mime=mime,
                size_bytes=info.size_bytes,
                width=entry.width,
                height=entry.height,
                duration_ms=entry.duration_ms,
                title=(entry.title or "导入的素材")[:200],
                caption=entry.caption,
                tags=tuple(t for t in entry.tags if t.strip()),
                license_note=origin.license_note if origin else None,
                provenance=MediaProvenance(
                    kind="imported",
                    import_job_id=import_job_id,
                    origin=origin,
                    license_note=origin.license_note if origin else None,
                ),
                created_at=now,
                updated_at=now,
            )
            await self.media_assets.add(a)
            self.collector.collect(MediaAssetCreated(world_id=world_id, asset_id=a.id))
            new_id = a.id
            logger.info("restore asset=%s → %s (origin=%s)", entry.id, new_id, origin.chain() if origin else None)
        await self._restore_bindings(world_id, entry, new_id, id_remap)
        return new_id

    async def _restore_bindings(
        self, world_id: WorldId, entry: ExportAsset, new_id: MediaAssetId, id_remap: Mapping[str, str]
    ) -> None:
        existing = {(b.target.kind, b.target.id, b.slot) for b in await self.media_bindings.for_asset(new_id)}
        restored = 0
        for b in entry.bindings:
            kind = b.target_kind
            target_id = world_id if kind == "world" else id_remap.get(b.target_id)
            if not target_id:
                logger.debug("restore asset=%s binding to %s:%s skipped (not remapped)", entry.id, kind, b.target_id)
                continue
            if (kind, target_id, b.slot) in existing:
                continue
            try:
                await self.media_binding_service.bind(
                    asset_id=new_id,
                    target={"kind": kind, "id": target_id},
                    slot=b.slot,
                    knowledge=_remap_knowledge(b, id_remap),
                    sort_order=b.sort_order,
                )
                restored += 1
            except DomainError as e:
                logger.warning(
                    "restore asset=%s binding %s:%s/%s skipped: %s %s",
                    entry.id,
                    kind,
                    target_id,
                    b.slot,
                    e.code,
                    e.message,
                )
        logger.debug("restore asset=%s → %s: %d binding(s) restored", entry.id, new_id, restored)


__all__ = ["MediaRestoreService"]
