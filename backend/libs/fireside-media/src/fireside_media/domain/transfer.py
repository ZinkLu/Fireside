"""导出 / 导入的素材条目（30-contracts/03 §7，CONVENTIONS §5.7）——有类型的记录，取代旧的 ``dict``。

- ``ExportAsset``：``repos.media_assets.assets_for_export(...)`` 的返回项 = 交换文档里 ``assets[]`` 的一条 + 内部
  ``blob_ref``（导出端据此取字节）。``provenance`` 是导出形态（去掉本地 id：generation_id / import_job_id），
  ``origin`` 链原样保留（不可洗白）。
- ``ExportAsset.from_document(m)``：导入端把交换文档里的一条（JSON 对象）解析回来，交给
  ``restore_imported_asset``。缺字段按缺省处理，形状不对的子项丢弃（导入是"尽力还原"）。
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any  # Any：仅开放 JSON 载荷

from fireside_kernel.ids import EntityId
from fireside_world.domain.model import Knowledge

from fireside_media.domain.asset import PROVENANCE_KINDS, MediaProvenance, MediaProvenanceKind, PromptSnapshot

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class ExportProvenance:
    """导出形态的出处：``MediaProvenance`` 去掉本地 id。JSON 形状与交换文档一致。"""

    kind: MediaProvenanceKind
    model: str | None = None
    provider: str | None = None
    prompt_snapshot: PromptSnapshot | None = None
    origin: ExportProvenance | None = None
    license_note: str | None = None

    @staticmethod
    def of(p: MediaProvenance, license_note: str | None = None) -> ExportProvenance:
        """``license_note`` 给出时（资产上的可改授权说明）覆盖出处里的初值。"""
        return ExportProvenance(
            kind=p.kind,
            model=p.model,
            provider=p.provider,
            prompt_snapshot=p.prompt_snapshot,
            origin=ExportProvenance.of(p.origin) if p.origin is not None else None,
            license_note=license_note if license_note is not None else p.license_note,
        )

    def root(self) -> ExportProvenance:
        p: ExportProvenance = self
        while p.origin is not None:
            p = p.origin
        return p

    def to_provenance(self) -> MediaProvenance:
        """还原成领域出处（作为导入资产的 ``origin``）。"""
        return MediaProvenance(
            kind=self.kind,
            model=self.model,
            provider=self.provider,
            prompt_snapshot=self.prompt_snapshot,
            origin=self.origin.to_provenance() if self.origin is not None else None,
            license_note=self.license_note,
        )

    @staticmethod
    def from_document(d: Mapping[str, Any]) -> ExportProvenance | None:
        """交换文档里的出处对象；类型不认识 → None（调用方丢弃 origin 并记日志）。"""
        kind = d.get("kind")
        if kind not in PROVENANCE_KINDS:
            return None
        snap = d.get("prompt_snapshot")
        origin = d.get("origin")
        return ExportProvenance(
            kind=kind,  # type: ignore[arg-type] - 已按 PROVENANCE_KINDS 校验
            model=_opt_str(d.get("model")),
            provider=_opt_str(d.get("provider")),
            prompt_snapshot=PromptSnapshot.from_dict(snap) if isinstance(snap, Mapping) else None,
            origin=ExportProvenance.from_document(origin) if isinstance(origin, Mapping) else None,
            license_note=_opt_str(d.get("license_note")),
        )


@dataclass(frozen=True, kw_only=True)
class ExportBinding:
    """``assets[].bindings[]``。``knowledge`` 对 fact 目标为 None（插图继承设定的知晓范围）。"""

    target_kind: str
    target_id: str
    slot: str
    sort_order: int = 0
    knowledge: Knowledge | None = None

    @staticmethod
    def from_document(d: Mapping[str, Any]) -> ExportBinding | None:
        kind, tid, slot = d.get("target_kind"), d.get("target_id"), d.get("slot")
        if not isinstance(kind, str) or not isinstance(slot, str):
            return None
        k = d.get("knowledge")
        knowledge = None
        if isinstance(k, Mapping) and kind != "fact":
            scope = k.get("scope", "common")
            known_by = tuple(EntityId(str(e)) for e in (k.get("known_by") or ()))
            knowledge = Knowledge(scope="secret" if scope == "secret" else "common", known_by=known_by)
        try:
            sort_order = int(d.get("sort_order") or 0)
        except (TypeError, ValueError):
            sort_order = 0
        return ExportBinding(
            target_kind=kind, target_id=str(tid or ""), slot=slot, sort_order=sort_order, knowledge=knowledge
        )


@dataclass(frozen=True, kw_only=True)
class ExportAsset:
    """30-contracts/03 §7 的 ``assets[]`` 条目 + 内部 ``blob_ref``（= ``sha256``）。"""

    id: str
    kind: str
    role: str
    mime: str
    sha256: str
    size_bytes: int
    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    filename: str
    title: str = ""
    caption: str | None = None
    tags: tuple[str, ...] = ()
    provenance: ExportProvenance | None = None
    bindings: tuple[ExportBinding, ...] = ()
    blob_ref: str = ""

    @staticmethod
    def from_document(d: Mapping[str, Any]) -> ExportAsset:
        """导入端：解析交换文档中的一条素材（JSON 对象，形状不受我们控制，所以逐项防御）。"""
        prov = d.get("provenance")
        provenance = ExportProvenance.from_document(prov) if isinstance(prov, Mapping) else None
        if isinstance(prov, Mapping) and provenance is None:
            logger.warning(
                "import asset %s has invalid provenance kind %r; origin dropped", d.get("id"), prov.get("kind")
            )
        bindings = tuple(
            b for b in (ExportBinding.from_document(x) for x in d.get("bindings") or () if isinstance(x, Mapping)) if b
        )
        sha = str(d.get("sha256") or "")
        return ExportAsset(
            id=str(d.get("id") or ""),
            kind=str(d.get("kind") or ""),
            role=str(d.get("role") or "other"),
            mime=str(d.get("mime") or ""),
            sha256=sha,
            size_bytes=_opt_int(d.get("size_bytes")) or 0,
            width=_opt_int(d.get("width")),
            height=_opt_int(d.get("height")),
            duration_ms=_opt_int(d.get("duration_ms")),
            filename=str(d.get("filename") or ""),
            title=str(d.get("title") or ""),
            caption=_opt_str(d.get("caption")),
            tags=tuple(str(t) for t in d.get("tags") or () if str(t).strip()),
            provenance=provenance,
            bindings=bindings,
            blob_ref=str(d.get("blob_ref") or sha),
        )


def _opt_str(v: object) -> str | None:
    return None if v is None else str(v)


def _opt_int(v: object) -> int | None:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float | str):
        try:
            return int(v)
        except ValueError:
            return None
    return None


__all__ = ["ExportAsset", "ExportBinding", "ExportProvenance"]
