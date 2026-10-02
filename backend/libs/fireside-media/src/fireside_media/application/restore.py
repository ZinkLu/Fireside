"""导入还原素材（CONVENTIONS §5.7，30-contracts/03 §7）。

出处随文件走：新资产 ``provenance.kind = imported``、``origin = 原出处``（不可洗白）；绑定按 ``id_remap``
重映射到新世界的目标，映射不到的绑定跳过。
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping
from typing import Any

from fireside_kernel.blobs import BlobRef, BlobStore
from fireside_kernel.errors import DomainError
from fireside_kernel.events import MediaAssetCreated
from fireside_kernel.ids import new_media_asset_id

from fireside_media.application.bindings import bind
from fireside_media.domain.asset import MEDIA_ROLES, MediaAsset, MediaProvenance, kind_of_mime
from fireside_media.domain.policy import looks_like_markup, sniff_mime
from fireside_media.domain.ports import MediaUow

logger = logging.getLogger(__name__)


def _origin(asset: Mapping[str, Any]) -> MediaProvenance | None:
    prov = asset.get("provenance")
    if not isinstance(prov, Mapping):
        return None
    try:
        return MediaProvenance.from_dict(prov)
    except DomainError:
        logger.warning("import asset %s has invalid provenance %r; origin dropped", asset.get("id"), prov)
        return None


def restore_imported_asset(
    blobs: BlobStore,
    uow: MediaUow,
    world_id: str,
    asset: dict[str, Any],
    data: bytes | None,
    *,
    import_job_id: str,
    id_remap: Mapping[str, str],
) -> str | None:
    """还原一条导出清单中的素材；返回新（或去重命中的既有）资产 id，缺字节 / 不合规时返回 None。"""
    src_id = asset.get("id")
    sha = str(asset.get("sha256") or "")
    if data is None:
        if sha and blobs.exists(BlobRef(sha)):
            data = blobs.read(BlobRef(sha))
            logger.info("restore asset=%s: bytes absent in bundle but blob %s exists locally", src_id, sha)
        else:
            logger.warning("restore asset=%s skipped: bytes missing (sha=%s)", src_id, sha or None)
            return None
    actual = hashlib.sha256(data).hexdigest()
    if sha and actual != sha:
        logger.warning("restore asset=%s skipped: sha256 mismatch (manifest %s, actual %s)", src_id, sha, actual)
        return None
    if looks_like_markup(data):
        logger.warning("restore asset=%s skipped: markup content", src_id)
        return None
    mime = sniff_mime(data)
    if mime is None:
        logger.warning("restore asset=%s skipped: unsupported bytes (manifest mime %s)", src_id, asset.get("mime"))
        return None
    info = blobs.put(data, mime=mime)
    existing = uow.media_assets.find_by_blob(world_id, info.ref)
    if existing is not None:
        new_id = existing.id
        logger.info("restore asset=%s dedupe hit existing=%s", src_id, new_id)
    else:
        kind = kind_of_mime(mime)
        role = asset.get("role")
        if role not in MEDIA_ROLES:
            role = "other"
        now = uow.clock.now()
        origin = _origin(asset)
        tags = asset.get("tags") or []
        a = MediaAsset(
            id=new_media_asset_id(),
            world_id=world_id,
            kind=kind,
            role=role,
            blob_ref=info.ref,
            mime=mime,  # type: ignore[arg-type]
            size_bytes=info.size_bytes,
            width=asset.get("width"),
            height=asset.get("height"),
            duration_ms=asset.get("duration_ms"),
            title=str(asset.get("title") or "导入的素材")[:200],
            caption=asset.get("caption"),
            tags=tuple(str(t) for t in tags if str(t).strip()),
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
        uow.media_assets.add(a)
        uow.collect(MediaAssetCreated(world_id=world_id, asset_id=a.id))
        new_id = a.id
        logger.info("restore asset=%s → %s (origin=%s)", src_id, new_id, origin.chain() if origin else None)
    existing_bindings = {(b.target.kind, b.target.id, b.slot) for b in uow.media_bindings.for_asset(new_id)}
    for b in asset.get("bindings") or []:
        kind = b.get("target_kind")
        old_target = b.get("target_id")
        target_id = world_id if kind == "world" else id_remap.get(str(old_target))
        if not target_id:
            logger.debug("restore asset=%s binding to %s:%s skipped (not remapped)", src_id, kind, old_target)
            continue
        slot = b.get("slot")
        if (kind, target_id, slot) in existing_bindings:
            continue
        k = b.get("knowledge") if kind != "fact" else None
        if isinstance(k, Mapping):
            k = {
                "scope": k.get("scope", "common"),
                "known_by": [id_remap[e] for e in k.get("known_by") or [] if e in id_remap],
            }
            if k["scope"] == "secret" and not k["known_by"]:
                logger.info("restore binding knowledge lost all known_by after remap; keeping secret with none")
        try:
            bind(
                uow,
                asset_id=new_id,
                target={"kind": kind, "id": target_id},
                slot=str(slot),
                knowledge=k,
                sort_order=int(b.get("sort_order") or 0),
            )
        except DomainError as e:
            logger.warning(
                "restore asset=%s binding %s:%s/%s skipped: %s %s", src_id, kind, target_id, slot, e.code, e.message
            )
    return new_id


__all__ = ["restore_imported_asset"]
