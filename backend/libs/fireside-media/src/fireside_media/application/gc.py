"""孤儿清理与完整性检查（19-media.md §4.8，14-store.md §4.13 doctor 项）。

建议在写事务内调用 ``gc_blobs``（持写锁，避免与并发上传竞争）；本用例不写库。
BlobStore 是同步的本地文件 IO：整段扫描 / 删除 / 抽样重算放到线程里跑，不占事件循环。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import random
from dataclasses import dataclass, field
from typing import Literal

from fireside_ioc import BaseService
from fireside_kernel.blobs import BlobRef, BlobStore

from fireside_media.domain.ports import MediaAssetRepository

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class GcReport:
    scanned: int
    orphans: int
    freed_bytes: int
    dry_run: bool
    orphan_refs: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, int]:
        return {"scanned": self.scanned, "orphans": self.orphans, "freed_bytes": self.freed_bytes}


@dataclass(frozen=True, kw_only=True)
class IntegrityCheck:
    name: str  # blobs_missing | blobs_orphans | blobs_integrity
    status: Literal["ok", "warn", "fail"]
    count: int = 0
    detail: str = ""
    refs: tuple[str, ...] = field(default_factory=tuple)


def _sweep(blobs: BlobStore, live: set[str], dry_run: bool) -> GcReport:
    scanned = 0
    orphans: list[str] = []
    freed = 0
    for ref in blobs.iter_refs():
        scanned += 1
        if ref in live:
            continue
        try:
            size = blobs.stat(ref).size_bytes
        except Exception:  # noqa: BLE001
            logger.debug("gc could not stat orphan %s", ref)
            size = 0
        orphans.append(ref)
        freed += size
        if not dry_run:
            blobs.delete(ref)
            logger.info("gc deleted orphan blob %s (%d bytes)", ref, size)
    report = GcReport(
        scanned=scanned, orphans=len(orphans), freed_bytes=freed, dry_run=dry_run, orphan_refs=tuple(orphans)
    )
    logger.info("gc_blobs dry_run=%s scanned=%d orphans=%d freed=%d", dry_run, scanned, len(orphans), freed)
    return report


def _check(blobs: BlobStore, live: list[str], sample: int, rng: random.Random) -> list[IntegrityCheck]:
    missing = sorted(ref for ref in live if not blobs.exists(BlobRef(ref)))
    present = set(blobs.iter_refs())
    orphans = sorted(present - set(live))
    pool = sorted(set(live) - set(missing))
    picked = rng.sample(pool, min(sample, len(pool))) if pool else []
    corrupt: list[str] = []
    for ref in picked:
        try:
            if hashlib.sha256(blobs.read(BlobRef(ref))).hexdigest() != ref:
                corrupt.append(ref)
        except Exception:  # noqa: BLE001
            corrupt.append(ref)
    out = [
        IntegrityCheck(
            name="blobs_missing",
            status="fail" if missing else "ok",
            count=len(missing),
            detail=f"{len(missing)} 个素材文件缺失",
            refs=tuple(missing),
        ),
        IntegrityCheck(
            name="blobs_orphans",
            status="warn" if orphans else "ok",
            count=len(orphans),
            detail=f"{len(orphans)} 个文件没有素材引用（可清理）",
            refs=tuple(orphans),
        ),
        IntegrityCheck(
            name="blobs_integrity",
            status="fail" if corrupt else "ok",
            count=len(corrupt),
            detail=f"抽查 {len(picked)} 个文件，{len(corrupt)} 个内容与摘要不符",
            refs=tuple(corrupt),
        ),
    ]
    logger.info(
        "media integrity: missing=%d orphans=%d corrupt=%d/%d", len(missing), len(orphans), len(corrupt), len(picked)
    )
    return out


class MediaGcService(BaseService):
    """孤儿 blob 清理与素材文件完整性检查。"""

    media_assets: MediaAssetRepository
    blobs: BlobStore

    async def gc_blobs(self, *, dry_run: bool = True) -> GcReport:
        """live = 全部资产（active ∪ archived）的 blob_ref；不在其中的 blob 是孤儿。"""
        live = set(await self.media_assets.blob_refs())
        logger.info("gc_blobs start dry_run=%s live=%d", dry_run, len(live))
        return await asyncio.to_thread(_sweep, self.blobs, live, dry_run)

    async def integrity_check(self, *, sample: int = 20, rng: random.Random | None = None) -> list[IntegrityCheck]:
        """只报数不删：缺失文件、孤儿文件、抽样重算 sha256。"""
        live = await self.media_assets.blob_refs()
        return await asyncio.to_thread(_check, self.blobs, list(live), sample, rng or random.Random())  # noqa: S311 - 抽样，不涉密码学


__all__ = ["GcReport", "IntegrityCheck", "MediaGcService"]
