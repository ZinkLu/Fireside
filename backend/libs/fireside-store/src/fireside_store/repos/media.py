"""media 仓储：media_assets / media_bindings / media_binding_knowledge / media_style_presets / media_generations。

出处与内容列（blob_ref / mime / size_bytes / kind / prov_kind / prov_json / world_id）由触发器
``trg_media_assets_bu_provenance`` 守护（改 → ``E_IMMUTABLE``）；可变元数据在 ``data_json``。
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import replace
from typing import Any

from fireside_kernel.clock import iso, parse_iso
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.paging import Page, decode_cursor, paginate
from fireside_media.domain.asset import MediaAsset, MediaProvenance, References
from fireside_media.domain.binding import MediaBinding, Target
from fireside_media.domain.generation import ACTIVE_STATUSES, GenerationJob
from fireside_media.domain.policy import EXT_OF_MIME
from fireside_media.domain.style import StylePreset
from fireside_world.domain.model import Knowledge

from fireside_store.codec import dumps, loads
from fireside_store.repos.base import SqliteRepo, jdump, jload, placeholders

logger = logging.getLogger(__name__)

EXPORT_INCLUDE = ("none", "uploaded_only", "all")


# ====================================================================== assets
def _asset(r: sqlite3.Row) -> MediaAsset:
    d = jload(r["data_json"], {})
    return MediaAsset(
        id=r["id"],
        world_id=r["world_id"],
        kind=r["kind"],
        role=r["role"],
        blob_ref=r["blob_ref"],
        mime=r["mime"],
        size_bytes=r["size_bytes"],
        width=d.get("width"),
        height=d.get("height"),
        duration_ms=d.get("duration_ms"),
        title=d.get("title") or "",
        caption=d.get("caption"),
        tags=tuple(d.get("tags") or ()),
        license_note=d.get("license_note"),
        provenance=MediaProvenance.from_dict(jload(r["prov_json"], {})),
        status=r["status"],
        created_at=parse_iso(r["created_at"]),
        updated_at=parse_iso(r["updated_at"]),  # type: ignore[arg-type]
    )


def _asset_data(a: MediaAsset) -> dict[str, Any]:
    return {
        "width": a.width,
        "height": a.height,
        "duration_ms": a.duration_ms,
        "title": a.title,
        "caption": a.caption,
        "tags": list(a.tags),
        "license_note": a.license_note,
    }


def _export_provenance(p: MediaProvenance, license_note: str | None = None) -> dict[str, Any]:
    """导出用出处：去掉本地 id（generation_id / import_job_id），origin 链原样保留。"""
    d = p.to_dict()
    d.pop("generation_id", None)
    d.pop("import_job_id", None)
    if p.origin is not None:
        d["origin"] = _export_provenance(p.origin)
    if license_note is not None:
        d["license_note"] = license_note
    return d


class SqliteMediaAssetRepository(SqliteRepo):
    def add(self, a: MediaAsset) -> None:
        self.exec(
            "INSERT INTO media_assets(id, world_id, kind, role, blob_ref, mime, size_bytes, prov_kind, prov_json,"
            " status, data_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                a.id,
                a.world_id,
                a.kind,
                a.role,
                a.blob_ref,
                a.mime,
                a.size_bytes,
                a.provenance.kind,
                jdump(a.provenance.to_dict()),
                a.status,
                jdump(_asset_data(a)),
                iso(a.created_at),
                iso(a.updated_at),
            ),
        )
        logger.debug("media asset row inserted id=%s ref=%s", a.id, a.blob_ref)

    def get(self, asset_id: str) -> MediaAsset | None:
        r = self.one("SELECT * FROM media_assets WHERE id = ?", (asset_id,))
        return _asset(r) if r else None

    def by_ids(self, ids: Iterable[str]) -> list[MediaAsset]:
        ids = list(dict.fromkeys(ids))
        if not ids:
            return []
        rows = self.all(f"SELECT * FROM media_assets WHERE id IN ({placeholders(len(ids))})", ids)  # noqa: S608
        order = {i: n for n, i in enumerate(ids)}
        return sorted((_asset(r) for r in rows), key=lambda a: order[a.id])

    def find_by_blob(self, world_id: str | None, ref: str) -> MediaAsset | None:
        if world_id is None:
            r = self.one(
                "SELECT * FROM media_assets WHERE world_id IS NULL AND blob_ref = ? ORDER BY id LIMIT 1", (ref,)
            )
        else:
            r = self.one(
                "SELECT * FROM media_assets WHERE world_id = ? AND blob_ref = ? ORDER BY id LIMIT 1", (world_id, ref)
            )
        return _asset(r) if r else None

    def update_meta(
        self,
        asset_id: str,
        *,
        title: str | None = None,
        caption: str | None = None,
        tags: Sequence[str] | None = None,
        role: str | None = None,
        status: str | None = None,
        license_note: str | None = None,
        clear: Sequence[str] = (),
    ) -> MediaAsset:
        r = self.one("SELECT * FROM media_assets WHERE id = ?", (asset_id,))
        if r is None:
            raise NotFound("media", asset_id, "素材不存在")
        d = jload(r["data_json"], {})
        if title is not None:
            d["title"] = title
        if caption is not None:
            d["caption"] = caption
        if tags is not None:
            d["tags"] = list(tags)
        if license_note is not None:
            d["license_note"] = license_note
        for key in clear:
            if key in ("caption", "license_note"):
                d[key] = None
        self.exec(
            "UPDATE media_assets SET role = ?, status = ?, data_json = ?, updated_at = ? WHERE id = ?",
            (role or r["role"], status or r["status"], jdump(d), self.now(), asset_id),
        )
        out = self.get(asset_id)
        assert out is not None
        return out

    def list(
        self,
        world_id: str | None,
        *,
        kind: str | None = None,
        role: str | None = None,
        status: str | None = "active",
        bound_to: Target | None = None,
        q: str | None = None,
        ids: Iterable[str] | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> Page[MediaAsset]:
        where: list[str] = []
        params: list[Any] = []
        if world_id is None:
            where.append("world_id IS NULL")
        else:
            where.append("world_id = ?")
            params.append(world_id)
        if kind:
            where.append("kind = ?")
            params.append(kind)
        if role:
            where.append("role = ?")
            params.append(role)
        if status:
            where.append("status = ?")
            params.append(status)
        if bound_to is not None:
            where.append("id IN (SELECT asset_id FROM media_bindings WHERE target_kind = ? AND target_id = ?)")
            params += [bound_to.kind, bound_to.id]
        if q:
            where.append(
                "(instr(lower(coalesce(json_extract(data_json,'$.title'),'')), lower(?)) > 0"
                " OR instr(lower(coalesce(json_extract(data_json,'$.caption'),'')), lower(?)) > 0"
                " OR instr(lower(coalesce(json_extract(data_json,'$.tags'),'')), lower(?)) > 0)"
            )
            params += [q, q, q]
        if ids is not None:
            id_list = list(ids)
            if not id_list:
                return Page([], None)
            where.append(f"id IN ({placeholders(len(id_list))})")
            params += id_list
        after = decode_cursor(cursor, "med")
        if after:
            where.append("id < ?")
            params.append(after)
        sql = f"SELECT * FROM media_assets WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?"  # noqa: S608
        rows = self.all(sql, [*params, limit + 1])
        return paginate([_asset(r) for r in rows], limit, lambda a: a.id)

    def delete(self, asset_id: str) -> None:
        self.exec("DELETE FROM media_assets WHERE id = ?", (asset_id,))
        logger.debug("media asset row deleted id=%s", asset_id)

    def references(self, asset_id: str) -> References:
        ents = [r[0] for r in self.all("SELECT id FROM entities WHERE avatar_ref = ? ORDER BY id", (asset_id,))]
        prns = [r[0] for r in self.all("SELECT id FROM principals WHERE avatar_ref = ? ORDER BY id", (asset_id,))]
        bnds = [r[0] for r in self.all("SELECT id FROM media_bindings WHERE asset_id = ? ORDER BY id", (asset_id,))]
        stys = [
            r[0]
            for r in self.all(
                "SELECT id FROM media_style_presets WHERE EXISTS (SELECT 1 FROM json_each(data_json, "
                "'$.reference_asset_ids') WHERE value = ?) ORDER BY id",
                (asset_id,),
            )
        ]
        return References(
            entity_avatar_ids=tuple(ents),
            principal_ids=tuple(prns),
            binding_ids=tuple(bnds),
            style_preset_ids=tuple(stys),
        )

    def blob_refs(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for r in self.all("SELECT blob_ref, id FROM media_assets ORDER BY id"):
            out.setdefault(r[0], []).append(r[1])
        return out

    # ------------------------------------------------------------ 导出（CONVENTIONS §5.7）
    def assets_for_export(
        self, world_id: str, *, act_ids: Sequence[str] = (), channel_id: str | None = None, include: str = "all"
    ) -> list[dict[str, Any]]:
        """30-contracts/03 §7 的 asset 条目 + ``"blob_ref"``。

        范围：本世界实体画像 + 目标落在范围内的绑定（world / 本世界 entity / 本世界 fact（世界层，或出生于
        ``act_ids`` 的剧本层）/ ``channel_id`` / ``act_ids`` 中的幕）。``uploaded_only`` 只带最初出处为
        uploaded 的素材（导入素材沿 origin 链判定）。插图所属 fact 是否随文档导出由读取端裁决。
        """
        if include not in EXPORT_INCLUDE:
            raise ValidationError("素材导出选项不正确", {"include": include, "allowed": list(EXPORT_INCLUDE)})
        if include == "none":
            return []
        acts = set(act_ids)
        entity_ids = {r[0] for r in self.all("SELECT id FROM entities WHERE world_id = ?", (world_id,))}
        fact_rows = self.all("SELECT id, layer, channel_id, born_act_id FROM facts WHERE world_id = ?", (world_id,))
        fact_ids = {
            r["id"]
            for r in fact_rows
            if r["layer"] == "world" or (channel_id and r["channel_id"] == channel_id and r["born_act_id"] in acts)
        }

        def in_scope(b: MediaBinding) -> bool:
            k, tid = b.target.kind, b.target.id
            return (
                (k == "world" and tid == world_id)
                or (k == "entity" and tid in entity_ids)
                or (k == "fact" and tid in fact_ids)
                or (k == "channel" and channel_id is not None and tid == channel_id)
                or (k == "act" and tid in acts)
            )

        bindings = [b for b in SqliteMediaBindingRepository(self.conn, self.uow).for_world(world_id) if in_scope(b)]
        avatar_ids = [
            r[0]
            for r in self.all(
                "SELECT avatar_ref FROM entities WHERE world_id = ? AND avatar_ref IS NOT NULL", (world_id,)
            )
        ]
        wanted = set(avatar_ids) | {b.asset_id for b in bindings}
        by_asset: dict[str, list[MediaBinding]] = {}
        for b in bindings:
            by_asset.setdefault(b.asset_id, []).append(b)
        out: list[dict[str, Any]] = []
        for a in sorted(self.by_ids(wanted), key=lambda x: x.id):
            if a.world_id != world_id:
                continue
            if include == "uploaded_only" and a.provenance.root().kind != "uploaded":
                continue
            ext = EXT_OF_MIME.get(a.mime, "bin")
            bs = sorted(by_asset.get(a.id, []), key=lambda b: (b.target.kind, b.target.id, b.slot, b.sort_order, b.id))
            entries = []
            for b in bs:
                e: dict[str, Any] = {
                    "target_kind": b.target.kind,
                    "target_id": b.target.id,
                    "slot": b.slot,
                    "sort_order": b.sort_order,
                }
                if b.knowledge is not None:
                    e["knowledge"] = {"scope": b.knowledge.scope, "known_by": list(b.knowledge.known_by)}
                entries.append(e)
            out.append(
                {
                    "id": a.id,
                    "kind": a.kind,
                    "role": a.role,
                    "mime": a.mime,
                    "sha256": a.blob_ref,
                    "size_bytes": a.size_bytes,
                    "width": a.width,
                    "height": a.height,
                    "duration_ms": a.duration_ms,
                    "filename": f"assets/{a.blob_ref}.{ext}",
                    "title": a.title,
                    "caption": a.caption,
                    "tags": list(a.tags),
                    "provenance": _export_provenance(a.provenance, a.license_note),
                    "bindings": entries,
                    "blob_ref": a.blob_ref,
                }
            )
        logger.info(
            "assets_for_export world=%s channel=%s acts=%d include=%s → %d asset(s)",
            world_id,
            channel_id,
            len(acts),
            include,
            len(out),
        )
        return out


# ====================================================================== bindings
class SqliteMediaBindingRepository(SqliteRepo):
    def _known_by(self, ids: Sequence[str]) -> dict[str, tuple[str, ...]]:
        if not ids:
            return {}
        out: dict[str, list[str]] = {}
        rows = self.all(
            f"SELECT binding_id, entity_id FROM media_binding_knowledge WHERE binding_id IN ({placeholders(len(ids))})"  # noqa: S608
            " ORDER BY rowid",
            list(ids),
        )
        for r in rows:
            out.setdefault(r[0], []).append(r[1])
        return {k: tuple(v) for k, v in out.items()}

    def _rows(self, rows: list[sqlite3.Row]) -> list[MediaBinding]:
        kb = self._known_by([r["id"] for r in rows if r["knowledge_scope"] == "secret"])
        out = []
        for r in rows:
            scope = r["knowledge_scope"]
            k = None if scope is None else Knowledge(scope=scope, known_by=kb.get(r["id"], ()))
            out.append(
                MediaBinding(
                    id=r["id"],
                    world_id=r["world_id"],
                    asset_id=r["asset_id"],
                    target=Target(kind=r["target_kind"], id=r["target_id"]),
                    slot=r["slot"],
                    knowledge=k,
                    sort_order=r["sort_order"],
                    created_at=parse_iso(r["created_at"]),  # type: ignore[arg-type]
                    updated_at=parse_iso(r["updated_at"]),  # type: ignore[arg-type]
                )
            )
        return out

    def _write_knowledge(self, binding_id: str, k: Knowledge | None) -> None:
        self.exec("DELETE FROM media_binding_knowledge WHERE binding_id = ?", (binding_id,))
        if k is not None and k.scope == "secret":
            for eid in k.known_by:
                self.exec(
                    "INSERT OR IGNORE INTO media_binding_knowledge(binding_id, entity_id) VALUES (?,?)",
                    (binding_id, eid),
                )

    def add(self, b: MediaBinding) -> MediaBinding | None:
        """单槽位冲突 → 先删旧绑定再插入，返回被替换者。"""
        from fireside_media.domain.binding import SLOT_RULES

        replaced = None
        if SLOT_RULES[b.slot].single:
            old = self.all(
                "SELECT * FROM media_bindings WHERE target_kind = ? AND target_id = ? AND slot = ?",
                (b.target.kind, b.target.id, b.slot),
            )
            if old:
                replaced = self._rows(old)[0]
                self.exec("DELETE FROM media_bindings WHERE id = ?", (replaced.id,))
                logger.debug("binding %s replaced by %s on %s/%s", replaced.id, b.id, b.target, b.slot)
        self.exec(
            "INSERT INTO media_bindings(id, asset_id, world_id, target_kind, target_id, slot, knowledge_scope,"
            " sort_order, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                b.id,
                b.asset_id,
                b.world_id,
                b.target.kind,
                b.target.id,
                b.slot,
                b.knowledge.scope if b.knowledge else None,
                b.sort_order,
                iso(b.created_at),
                iso(b.updated_at),
            ),
        )
        self._write_knowledge(b.id, b.knowledge)
        return replaced

    def get(self, binding_id: str) -> MediaBinding | None:
        rows = self.all("SELECT * FROM media_bindings WHERE id = ?", (binding_id,))
        return self._rows(rows)[0] if rows else None

    def remove(self, binding_id: str) -> None:
        self.exec("DELETE FROM media_bindings WHERE id = ?", (binding_id,))

    def update_knowledge(self, binding_id: str, knowledge: Knowledge) -> MediaBinding:
        self.exec(
            "UPDATE media_bindings SET knowledge_scope = ?, updated_at = ? WHERE id = ?",
            (knowledge.scope, self.now(), binding_id),
        )
        self._write_knowledge(binding_id, knowledge)
        out = self.get(binding_id)
        if out is None:
            raise NotFound("binding", binding_id, "绑定不存在")
        return out

    def for_target(self, target: Target) -> list[MediaBinding]:
        return self._rows(
            self.all(
                "SELECT * FROM media_bindings WHERE target_kind = ? AND target_id = ? ORDER BY slot, sort_order, id",
                (target.kind, target.id),
            )
        )

    def for_targets(self, targets: Iterable[Target]) -> list[MediaBinding]:
        ts = list(dict.fromkeys((t.kind, t.id) for t in targets))
        if not ts:
            return []
        cond = " OR ".join("(target_kind = ? AND target_id = ?)" for _ in ts)
        params = [x for t in ts for x in t]
        return self._rows(self.all(f"SELECT * FROM media_bindings WHERE {cond} ORDER BY slot, sort_order, id", params))  # noqa: S608

    def for_asset(self, asset_id: str) -> list[MediaBinding]:
        return self._rows(self.all("SELECT * FROM media_bindings WHERE asset_id = ? ORDER BY id", (asset_id,)))

    def for_world(self, world_id: str) -> list[MediaBinding]:
        return self._rows(self.all("SELECT * FROM media_bindings WHERE world_id = ? ORDER BY id", (world_id,)))


# ====================================================================== style presets
class SqliteStylePresetRepository(SqliteRepo):
    def _row(self, r: sqlite3.Row) -> StylePreset:
        p = loads(StylePreset, r["data_json"])
        assert p is not None
        return replace(p, is_default=bool(r["is_default"]), name=r["name"])

    def add(self, p: StylePreset) -> None:
        self.exec(
            "INSERT INTO media_style_presets(id, world_id, name, is_default, data_json, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (p.id, p.world_id, p.name, int(p.is_default), dumps(p), iso(p.created_at), iso(p.updated_at)),
        )

    def get(self, preset_id: str) -> StylePreset | None:
        r = self.one("SELECT * FROM media_style_presets WHERE id = ?", (preset_id,))
        return self._row(r) if r else None

    def update(self, p: StylePreset) -> None:
        self.exec(
            "UPDATE media_style_presets SET name = ?, data_json = ?, updated_at = ? WHERE id = ?",
            (p.name, dumps(p), iso(p.updated_at), p.id),
        )

    def delete(self, preset_id: str) -> None:
        self.exec("DELETE FROM media_style_presets WHERE id = ?", (preset_id,))

    def list(self, world_id: str) -> list[StylePreset]:
        return [
            self._row(r)
            for r in self.all(
                "SELECT * FROM media_style_presets WHERE world_id = ? ORDER BY created_at, id", (world_id,)
            )
        ]

    def set_default(self, world_id: str, preset_id: str | None) -> None:
        self.exec("UPDATE media_style_presets SET is_default = 0 WHERE world_id = ? AND is_default = 1", (world_id,))
        if preset_id is not None:
            self.exec(
                "UPDATE media_style_presets SET is_default = 1, updated_at = ? WHERE id = ? AND world_id = ?",
                (self.now(), preset_id, world_id),
            )

    def default_for(self, world_id: str) -> StylePreset | None:
        r = self.one("SELECT * FROM media_style_presets WHERE world_id = ? AND is_default = 1", (world_id,))
        return self._row(r) if r else None


# ====================================================================== generation jobs
class SqliteGenerationJobRepository(SqliteRepo):
    def _row(self, r: sqlite3.Row) -> GenerationJob:
        j = loads(GenerationJob, r["data_json"])
        assert j is not None
        return j

    def add(self, job: GenerationJob) -> None:
        self.exec(
            "INSERT INTO media_generations(id, world_id, status, data_json, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?)",
            (job.id, job.world_id, job.status, dumps(job), iso(job.created_at), iso(job.updated_at)),
        )

    def get(self, job_id: str) -> GenerationJob | None:
        r = self.one("SELECT * FROM media_generations WHERE id = ?", (job_id,))
        return self._row(r) if r else None

    def update(self, job: GenerationJob) -> None:
        self.exec(
            "UPDATE media_generations SET status = ?, data_json = ?, updated_at = ? WHERE id = ?",
            (job.status, dumps(job), iso(job.updated_at), job.id),
        )

    def list(
        self, world_id: str, *, status: str | None = None, cursor: str | None = None, limit: int = 50
    ) -> Page[GenerationJob]:
        where = ["world_id = ?"]
        params: list[Any] = [world_id]
        if status:
            where.append("status = ?")
            params.append(status)
        after = decode_cursor(cursor, "gen")
        if after:
            where.append("id < ?")
            params.append(after)
        rows = self.all(
            f"SELECT * FROM media_generations WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?",  # noqa: S608
            [*params, limit + 1],
        )
        return paginate([self._row(r) for r in rows], limit, lambda j: j.id)

    def active_count(self, world_id: str) -> int:
        r = self.one(
            f"SELECT COUNT(*) FROM media_generations WHERE world_id = ? AND status IN "  # noqa: S608
            f"({placeholders(len(ACTIVE_STATUSES))})",
            [world_id, *sorted(ACTIVE_STATUSES)],
        )
        return int(r[0]) if r else 0

    def active(self) -> list[GenerationJob]:
        rows = self.all(
            f"SELECT * FROM media_generations WHERE status IN ({placeholders(len(ACTIVE_STATUSES))}) ORDER BY id",  # noqa: S608
            sorted(ACTIVE_STATUSES),
        )
        return [self._row(r) for r in rows]


__all__ = [
    "SqliteGenerationJobRepository",
    "SqliteMediaAssetRepository",
    "SqliteMediaBindingRepository",
    "SqliteStylePresetRepository",
]
