"""Persist assets and check their live and frozen references."""

from __future__ import annotations

import builtins
import logging
from collections.abc import Iterable, Sequence

from fireside_kernel.errors import DomainError, ErrorCode, NotFound
from fireside_kernel.paging import Page, decode_cursor, paginate
from sqlalchemy import ColumnElement, Select, func, literal_column, or_, select, text, update

from fireside.models.ids import MediaAssetId, WorldId
from fireside.models.media import FaceFocus, MediaAsset, MediaRole, MediaStatus, References
from fireside.store.entities.access import PrincipalEntity
from fireside.store.entities.games import SeatEntity
from fireside.store.entities.media import MediaAssetData, MediaAssetEntity
from fireside.store.entities.world import EntityEntity
from fireside.store.orm.repository import BaseEntityRepository
from fireside.store.orm.session import get_clock

logger = logging.getLogger(__name__)


def _asset_id(a: MediaAsset) -> str:
    return a.id


_E = MediaAssetEntity
_CLEARABLE = frozenset({"caption", "license_note", "focus"})


def _contains_ci(expr: ColumnElement[str], q: str) -> ColumnElement[bool]:
    """Match a case-insensitive substring using SQLite instr."""
    return func.instr(func.lower(func.coalesce(expr, "")), func.lower(q)) > 0


# ====================================================================== assets
class MediaAssetRepository(BaseEntityRepository[MediaAssetEntity]):
    async def _assets(self, stmt: Select[MediaAssetEntity]) -> builtins.list[MediaAsset]:
        """Load fresh asset rows and convert them to domain values."""
        rows = await self._execute(stmt.execution_options(populate_existing=True))
        return [e.to_domain() for e in rows.scalars()]

    async def add(self, a: MediaAsset) -> None:
        await self._add_entity(MediaAssetEntity.from_domain(a))
        logger.debug("media asset row inserted id=%s ref=%s", a.id, a.blob_ref)

    async def get(self, asset_id: MediaAssetId) -> MediaAsset | None:
        found = await self._assets(select(MediaAssetEntity).where(MediaAssetEntity.id == asset_id))
        return found[0] if found else None

    async def find_by_blob(self, world_id: WorldId | None, ref: str) -> MediaAsset | None:
        world_cond = MediaAssetEntity.world_id.is_(None) if world_id is None else MediaAssetEntity.world_id == world_id
        found = await self._assets(
            select(MediaAssetEntity)
            .where(world_cond, MediaAssetEntity.blob_ref == ref)
            .order_by(MediaAssetEntity.id)
            .limit(1)
        )
        return found[0] if found else None

    async def get_many(self, asset_ids: Iterable[MediaAssetId]) -> builtins.list[MediaAsset]:
        """Return the assets with these ids, in any world and with any status."""
        wanted = sorted(set(asset_ids))
        if not wanted:
            return []
        return await self._assets(select(MediaAssetEntity).where(MediaAssetEntity.id.in_(wanted)))

    async def images_by_blob(self, ref: str) -> builtins.list[MediaAsset]:
        """Return every image asset stored under this digest, in any world and with any status."""
        return await self._assets(
            select(MediaAssetEntity)
            .where(MediaAssetEntity.blob_ref == ref, MediaAssetEntity.kind == "image")
            .order_by(MediaAssetEntity.id)
        )

    async def update_meta(
        self,
        asset_id: MediaAssetId,
        *,
        title: str | None = None,
        caption: str | None = None,
        tags: Sequence[str] | None = None,
        role: str | None = None,
        status: str | None = None,
        license_note: str | None = None,
        focus: FaceFocus | None = None,
        clear: Sequence[str] = (),
    ) -> MediaAsset:
        cur = await self.get(asset_id)
        if cur is None:
            raise NotFound("media", asset_id, "Media asset not found")
        changes: dict[str, object] = {}
        if title is not None:
            changes["title"] = title
        if caption is not None:
            changes["caption"] = caption
        if tags is not None:
            changes["tags"] = tuple(tags)
        if license_note is not None:
            changes["license_note"] = license_note
        if focus is not None:
            changes["focus"] = focus
        for key in clear:
            if key in _CLEARABLE:
                changes[key] = None
        # Keys refer to mutable MediaAsset fields; the service validates roles against MEDIA_ROLES and accepts only
        # active and archived statuses.
        out = cur.model_copy(
            update={
                **changes,
                "role": role or cur.role,
                "status": status or cur.status,
                "updated_at": get_clock().now(),
            }
        )
        new_role: MediaRole = out.role
        new_status: MediaStatus = out.status
        await self._execute(
            update(MediaAssetEntity)
            .where(MediaAssetEntity.id == asset_id)
            .values(role=new_role, status=new_status, data=MediaAssetData.of(out), updated_at=out.updated_at)
            .execution_options(synchronize_session=False)
        )
        logger.debug("media asset meta updated id=%s fields=%s", asset_id, sorted({*changes, "role", "status"}))
        return out

    async def delete(self, asset_id: MediaAssetId) -> None:
        await self._delete_by_id(asset_id)
        logger.debug("media asset row deleted id=%s", asset_id)

    async def check_container_deletion(self, world_id: WorldId) -> None:
        assets = await self._execute(select(MediaAssetEntity.id).where(MediaAssetEntity.world_id == world_id))
        local = set(
            (await self._execute(select(EntityEntity.id).where(EntityEntity.container_id == world_id))).scalars()
        )
        for asset_id in assets.scalars():
            refs = await self.references(asset_id)
            external = refs.model_copy(
                update={
                    "entity_avatar_ids": tuple(key for key in refs.entity_avatar_ids if key not in local),
                    "entity_meta_ids": tuple(key for key in refs.entity_meta_ids if key not in local),
                }
            )
            if not external.empty:
                raise DomainError(
                    ErrorCode.E_MEDIA_IN_USE,
                    "Container media is still in use",
                    {"asset_id": asset_id, **external.to_dict()},
                )

    async def references(self, asset_id: MediaAssetId) -> References:
        ents = await self._execute(
            select(EntityEntity.id).where(EntityEntity.avatar_ref == asset_id).order_by(EntityEntity.id)
        )
        meta_ents = await self._execute(
            text("""SELECT DISTINCT d.id FROM documents d, json_tree(d.meta_json) t
                    WHERE t.type = 'text' AND t.value = :asset_id ORDER BY d.id"""),
            {"asset_id": asset_id},
        )
        prns = await self._execute(
            select(PrincipalEntity.id).where(PrincipalEntity.avatar_ref == asset_id).order_by(PrincipalEntity.id)
        )
        seats = await self._execute(
            select(SeatEntity.id).where(SeatEntity.avatar_ref == asset_id).order_by(SeatEntity.id)
        )
        # Frozen versions retain avatar references in content_json.entities[].avatar_ref, and any asset named
        # by a document's typed metadata.
        versions = await self._execute(
            select(literal_column("mv.id"))
            .select_from(text("module_versions AS mv, json_each(mv.content_json, '$.entities') AS ent"))
            .where(
                text(
                    "json_extract(ent.value, '$.avatar_ref') = :asset_id OR EXISTS ("
                    "SELECT 1 FROM json_tree(ent.value, '$.meta') t WHERE t.type = 'text' AND t.value = :asset_id)"
                )
            )
            .distinct()
            .order_by(text("mv.id")),
            {"asset_id": asset_id},
        )
        snapshots = await self._execute(
            text("""SELECT DISTINCT r.id FROM rule_snapshots r, json_each(r.content_json, '$.documents') doc
                 WHERE json_extract(doc.value, '$.avatar_ref') = :asset_id OR EXISTS (
                     SELECT 1 FROM json_tree(doc.value, '$.meta') t WHERE t.type = 'text' AND t.value = :asset_id)
                 ORDER BY r.id"""),
            {"asset_id": asset_id},
        )
        world_snapshots = await self._execute(
            text("""SELECT DISTINCT snapshot_id FROM world_snapshot_documents
                    WHERE (json_extract(document_json, '$.avatar_ref') = :asset_id OR EXISTS (
                        SELECT 1 FROM json_tree(document_json, '$.meta') t
                        WHERE t.type = 'text' AND t.value = :asset_id)) AND snapshot_id IN (
                        SELECT json_extract(s.value, '$.snapshot_id') FROM modules m, json_each(m.sources_json) s
                        UNION
                        SELECT json_extract(s.value, '$.snapshot_id') FROM module_versions v,
                            json_each(v.content_json, '$.sources') s
                    ) ORDER BY snapshot_id"""),
            {"asset_id": asset_id},
        )
        return References(
            world_snapshot_ids=tuple(world_snapshots.scalars()),
            entity_avatar_ids=tuple(ents.scalars()),
            entity_meta_ids=tuple(meta_ents.scalars()),
            principal_ids=tuple(prns.scalars()),
            seat_ids=tuple(seats.scalars()),
            module_version_ids=tuple(versions.scalars()),
            rule_snapshot_ids=tuple(snapshots.scalars()),
        )

    # Keep this method last so its name does not shadow list in type annotations.
    async def list(
        self,
        world_id: WorldId | None,
        *,
        kind: str | None = None,
        role: str | None = None,
        status: str | None = "active",
        q: str | None = None,
        ids: Iterable[MediaAssetId] | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> Page[MediaAsset]:
        conds: list[ColumnElement[bool]] = [_E.world_id.is_(None) if world_id is None else _E.world_id == world_id]
        if kind:
            conds.append(_E.kind == kind)
        if role:
            conds.append(_E.role == role)
        if status:
            conds.append(_E.status == status)
        if q:
            data_col = literal_column("media_assets.data_json")
            conds.append(
                or_(
                    _contains_ci(func.json_extract(data_col, "$.title"), q),
                    _contains_ci(func.json_extract(data_col, "$.caption"), q),
                    _contains_ci(func.json_extract(data_col, "$.tags"), q),
                )
            )
        if ids is not None:
            id_list = list(ids)
            if not id_list:
                return Page(items=(), next_cursor=None)
            conds.append(_E.id.in_(id_list))
        after = decode_cursor(cursor, "med")
        if after:
            conds.append(_E.id < after)
        items = await self._assets(select(_E).where(*conds).order_by(_E.id.desc()).limit(limit + 1))
        return paginate(items, limit, _asset_id)


__all__ = ["MediaAssetRepository"]
