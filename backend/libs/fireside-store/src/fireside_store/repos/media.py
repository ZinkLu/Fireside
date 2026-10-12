"""media 仓储（ORM）：media_assets / media_bindings / media_binding_knowledge / media_style_presets /
media_generations / media_voice_profiles / media_voice_lines。

出处与内容列（blob_ref / mime / size_bytes / kind / prov_kind / prov_json / world_id）由触发器
``trg_media_assets_bu_provenance`` 守护（改 → ``E_IMMUTABLE``）；可变元数据在 ``data_json``。
更新语句只 SET 可变列，触发器不会被误触发。
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import replace

from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.ids import (
    ActId,
    BindingId,
    ChannelId,
    EntityId,
    EventId,
    FactId,
    GenerationId,
    MediaAssetId,
    StylePresetId,
    VoiceProfileId,
    WorldId,
)
from fireside_kernel.paging import Page, decode_cursor, paginate
from fireside_media.domain.asset import MediaAsset, MediaRole, MediaStatus, References
from fireside_media.domain.binding import SLOT_RULES, MediaBinding, Target
from fireside_media.domain.generation import ACTIVE_STATUSES, GenerationJob
from fireside_media.domain.policy import EXT_OF_MIME
from fireside_media.domain.style import StylePreset
from fireside_media.domain.transfer import ExportAsset, ExportBinding, ExportProvenance
from fireside_media.domain.voice import NARRATOR, VoiceLine, VoiceProfile
from fireside_world.domain.model import Knowledge
from sqlalchemy import ColumnElement, Select, and_, delete, exists, func, insert, literal_column, or_, select, update

from fireside_store.entities.access import PrincipalEntity
from fireside_store.entities.channel import EventEntity
from fireside_store.entities.media import (
    MediaAssetData,
    MediaAssetEntity,
    MediaBindingEntity,
    MediaBindingKnowledgeEntity,
    MediaGenerationEntity,
    MediaStylePresetEntity,
    MediaVoiceLineEntity,
    MediaVoiceProfileEntity,
)
from fireside_store.entities.world import EntityEntity, FactEntity
from fireside_store.orm.repository import BaseEntityRepository
from fireside_store.orm.session import get_clock

logger = logging.getLogger(__name__)


def _asset_id(a: MediaAsset) -> str:
    return a.id


def _job_id(j: GenerationJob) -> str:
    return j.id


# 查询里常用的实体简写
_E = MediaAssetEntity
_B = MediaBindingEntity
_K = MediaBindingKnowledgeEntity
_S = MediaStylePresetEntity
_G = MediaGenerationEntity
_VP = MediaVoiceProfileEntity
_VL = MediaVoiceLineEntity

EXPORT_INCLUDE = ("none", "uploaded_only", "all")
_CLEARABLE = frozenset({"caption", "license_note"})


def _contains_ci(expr: ColumnElement[str], q: str) -> ColumnElement[bool]:
    """大小写不敏感的子串匹配（``instr(lower(coalesce(x,'')), lower(q)) > 0``）。"""
    return func.instr(func.lower(func.coalesce(expr, "")), func.lower(q)) > 0


# ====================================================================== assets
class SqlMediaAssetRepository(BaseEntityRepository[MediaAssetEntity]):
    async def _assets(self, stmt: Select[MediaAssetEntity]) -> list[MediaAsset]:
        """实体只在这里转成领域对象；``populate_existing`` 让同一会话里先前载入的实体也拿到最新行。"""
        rows = await self._execute(stmt.execution_options(populate_existing=True))
        return [e.to_domain() for e in rows.scalars()]

    async def add(self, a: MediaAsset) -> None:
        await self._add_entity(MediaAssetEntity.from_domain(a))
        logger.debug("media asset row inserted id=%s ref=%s", a.id, a.blob_ref)

    async def get(self, asset_id: MediaAssetId) -> MediaAsset | None:
        found = await self._assets(select(MediaAssetEntity).where(MediaAssetEntity.id == asset_id))
        return found[0] if found else None

    async def by_ids(self, ids: Iterable[MediaAssetId]) -> list[MediaAsset]:
        wanted = list(dict.fromkeys(ids))
        if not wanted:
            return list[MediaAsset]()
        order = {i: n for n, i in enumerate(wanted)}
        found = await self._assets(select(MediaAssetEntity).where(MediaAssetEntity.id.in_(wanted)))
        return sorted(found, key=lambda a: order[a.id])

    async def find_by_blob(self, world_id: WorldId | None, ref: str) -> MediaAsset | None:
        world_cond = MediaAssetEntity.world_id.is_(None) if world_id is None else MediaAssetEntity.world_id == world_id
        found = await self._assets(
            select(MediaAssetEntity)
            .where(world_cond, MediaAssetEntity.blob_ref == ref)
            .order_by(MediaAssetEntity.id)
            .limit(1)
        )
        return found[0] if found else None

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
        clear: Sequence[str] = (),
    ) -> MediaAsset:
        cur = await self.get(asset_id)
        if cur is None:
            raise NotFound("media", asset_id, "素材不存在")
        changes: dict[str, object] = {}
        if title is not None:
            changes["title"] = title
        if caption is not None:
            changes["caption"] = caption
        if tags is not None:
            changes["tags"] = tuple(tags)
        if license_note is not None:
            changes["license_note"] = license_note
        for key in clear:
            if key in _CLEARABLE:
                changes[key] = None
        out = replace(
            cur,
            **changes,  # type: ignore[arg-type] - 键都是 MediaAsset 的可变字段
            role=role or cur.role,  # type: ignore[arg-type] - 由用例按 MEDIA_ROLES 校验
            status=status or cur.status,  # type: ignore[arg-type] - 只有 active / archived
            updated_at=get_clock().now(),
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

    async def references(self, asset_id: MediaAssetId) -> References:
        ents = await self._execute(
            select(EntityEntity.id).where(EntityEntity.avatar_ref == asset_id).order_by(EntityEntity.id)
        )
        prns = await self._execute(
            select(PrincipalEntity.id).where(PrincipalEntity.avatar_ref == asset_id).order_by(PrincipalEntity.id)
        )
        bnds = await self._execute(
            select(MediaBindingEntity.id).where(MediaBindingEntity.asset_id == asset_id).order_by(MediaBindingEntity.id)
        )
        refs = func.json_each(literal_column("media_style_presets.data_json"), "$.reference_asset_ids").table_valued(
            "value"
        )
        stys = await self._execute(
            select(MediaStylePresetEntity.id)
            .where(exists(select(literal_column("1")).select_from(refs).where(refs.c.value == asset_id)))
            .order_by(MediaStylePresetEntity.id)
        )
        return References(
            entity_avatar_ids=tuple(ents.scalars()),
            principal_ids=tuple(prns.scalars()),
            binding_ids=tuple(bnds.scalars()),
            style_preset_ids=tuple(stys.scalars()),
        )

    async def blob_refs(self) -> dict[str, list[MediaAssetId]]:
        rows = await self._execute(select(MediaAssetEntity.blob_ref, MediaAssetEntity.id).order_by(MediaAssetEntity.id))
        out: dict[str, list[MediaAssetId]] = {}
        for row in rows.mappings():
            ref: str = row["blob_ref"]
            asset_id: MediaAssetId = row["id"]
            out.setdefault(ref, []).append(asset_id)
        return out

    # ------------------------------------------------------------ 导出（CONVENTIONS §5.7）
    async def assets_for_export(
        self,
        world_id: WorldId,
        *,
        act_ids: Sequence[ActId] = (),
        channel_id: ChannelId | None = None,
        include: str = "all",
    ) -> list[ExportAsset]:
        """30-contracts/03 §7 的 asset 条目（``ExportAsset``，含内部 ``blob_ref``）。

        范围：本世界实体画像 + 目标落在范围内的绑定（world / 本世界 entity / 本世界 fact（世界层，或出生于
        ``act_ids`` 的剧本层）/ ``channel_id`` / ``act_ids`` 中的幕）。``uploaded_only`` 只带最初出处为
        uploaded 的素材（导入素材沿 origin 链判定）。插图所属 fact 是否随文档导出由读取端裁决。
        """
        if include not in EXPORT_INCLUDE:
            raise ValidationError("素材导出选项不正确", {"include": include, "allowed": list(EXPORT_INCLUDE)})
        if include == "none":
            return list[ExportAsset]()
        acts = set(act_ids)
        entity_ids = set(
            (await self._execute(select(EntityEntity.id).where(EntityEntity.world_id == world_id))).scalars()
        )
        fact_rows = await self._execute(
            select(FactEntity.id, FactEntity.layer, FactEntity.channel_id, FactEntity.born_act_id).where(
                FactEntity.world_id == world_id
            )
        )
        fact_ids: set[FactId] = set()
        for row in fact_rows.mappings():
            fid: FactId = row["id"]
            layer: str = row["layer"]
            if layer == "world" or (channel_id and row["channel_id"] == channel_id and row["born_act_id"] in acts):
                fact_ids.add(fid)

        def in_scope(b: MediaBinding) -> bool:
            k, tid = b.target.kind, b.target.id
            return (
                (k == "world" and tid == world_id)
                or (k == "entity" and tid in entity_ids)
                or (k == "fact" and tid in fact_ids)
                or (k == "channel" and channel_id is not None and tid == channel_id)
                or (k == "act" and tid in acts)
            )

        bindings = [b for b in await SqlMediaBindingRepository().for_world(world_id) if in_scope(b)]
        avatars = await self._execute(
            select(EntityEntity.avatar_ref).where(
                EntityEntity.world_id == world_id, EntityEntity.avatar_ref.is_not(None)
            )
        )
        wanted = {MediaAssetId(r) for r in avatars.scalars() if r} | {b.asset_id for b in bindings}
        by_asset: dict[MediaAssetId, list[MediaBinding]] = {}
        for b in bindings:
            by_asset.setdefault(b.asset_id, []).append(b)
        out: list[ExportAsset] = []
        for a in sorted(await self.by_ids(wanted), key=lambda x: x.id):
            if a.world_id != world_id:
                continue
            if include == "uploaded_only" and a.provenance.root().kind != "uploaded":
                continue
            bs = sorted(by_asset.get(a.id, []), key=lambda b: (b.target.kind, b.target.id, b.slot, b.sort_order, b.id))
            out.append(
                ExportAsset(
                    id=a.id,
                    kind=a.kind,
                    role=a.role,
                    mime=a.mime,
                    sha256=a.blob_ref,
                    size_bytes=a.size_bytes,
                    width=a.width,
                    height=a.height,
                    duration_ms=a.duration_ms,
                    filename=f"assets/{a.blob_ref}.{EXT_OF_MIME.get(a.mime, 'bin')}",
                    title=a.title,
                    caption=a.caption,
                    tags=a.tags,
                    provenance=ExportProvenance.of(a.provenance, a.license_note),
                    bindings=tuple(
                        ExportBinding(
                            target_kind=b.target.kind,
                            target_id=b.target.id,
                            slot=b.slot,
                            sort_order=b.sort_order,
                            knowledge=b.knowledge,
                        )
                        for b in bs
                    ),
                    blob_ref=a.blob_ref,
                )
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

    # 放在类末尾：方法名 ``list`` 会遮住类体里后续注解中的内置 ``list``
    async def list(
        self,
        world_id: WorldId | None,
        *,
        kind: str | None = None,
        role: str | None = None,
        status: str | None = "active",
        bound_to: Target | None = None,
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
        if bound_to is not None:
            conds.append(
                _E.id.in_(
                    select(MediaBindingEntity.asset_id).where(
                        MediaBindingEntity.target_kind == bound_to.kind, MediaBindingEntity.target_id == bound_to.id
                    )
                )
            )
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


# ====================================================================== bindings
class SqlMediaBindingRepository(BaseEntityRepository[MediaBindingEntity]):
    async def _known_by(self, ids: Sequence[BindingId]) -> dict[BindingId, tuple[EntityId, ...]]:
        if not ids:
            return {}
        rows = await self._execute(
            select(_K.binding_id, _K.entity_id).where(_K.binding_id.in_(list(ids))).order_by(literal_column("rowid"))
        )
        out: dict[BindingId, list[EntityId]] = {}
        for row in rows.mappings():
            binding_id: BindingId = row["binding_id"]
            entity_id: EntityId = row["entity_id"]
            out.setdefault(binding_id, []).append(entity_id)
        return {k: tuple(v) for k, v in out.items()}

    async def _bindings(self, *conds: ColumnElement[bool], by_target: bool = False) -> list[MediaBinding]:
        order = (_B.slot, _B.sort_order, _B.id) if by_target else (_B.id,)
        rows = list(
            (await self._execute(select(_B).where(*conds).order_by(*order).execution_options(populate_existing=True)))
            .scalars()
            .all()
        )
        kb = await self._known_by([r.id for r in rows if r.knowledge_scope == "secret"])
        return [r.to_domain(kb.get(r.id, ())) for r in rows]

    async def _write_knowledge(self, binding_id: BindingId, k: Knowledge | None) -> None:
        await self._execute(delete(_K).where(_K.binding_id == binding_id))
        if k is not None and k.scope == "secret":
            known = list(dict.fromkeys(k.known_by))
            if known:
                await self._execute(insert(_K).values([{"binding_id": binding_id, "entity_id": e} for e in known]))

    async def add(self, b: MediaBinding) -> MediaBinding | None:
        """单槽位冲突 → 先删旧绑定再插入，返回被替换者。"""
        replaced = None
        if SLOT_RULES[b.slot].single:
            old = await self._bindings(_B.target_kind == b.target.kind, _B.target_id == b.target.id, _B.slot == b.slot)
            if old:
                replaced = old[0]
                await self._execute(delete(_B).where(_B.id == replaced.id))
                logger.debug("binding %s replaced by %s on %s/%s", replaced.id, b.id, b.target, b.slot)
        await self._add_entity(MediaBindingEntity.from_domain(b))
        await self._write_knowledge(b.id, b.knowledge)
        return replaced

    async def get(self, binding_id: BindingId) -> MediaBinding | None:
        found = await self._bindings(MediaBindingEntity.id == binding_id)
        return found[0] if found else None

    async def remove(self, binding_id: BindingId) -> None:
        await self._delete_by_id(binding_id)

    async def update_knowledge(self, binding_id: BindingId, knowledge: Knowledge) -> MediaBinding:
        await self._execute(
            update(MediaBindingEntity)
            .where(MediaBindingEntity.id == binding_id)
            .values(knowledge_scope=knowledge.scope, updated_at=get_clock().now())
            .execution_options(synchronize_session=False)
        )
        await self._write_knowledge(binding_id, knowledge)
        out = await self.get(binding_id)
        if out is None:
            raise NotFound("binding", binding_id, "绑定不存在")
        return out

    async def for_target(self, target: Target) -> list[MediaBinding]:
        return await self._bindings(_B.target_kind == target.kind, _B.target_id == target.id, by_target=True)

    async def for_targets(self, targets: Iterable[Target]) -> list[MediaBinding]:
        ts = list(dict.fromkeys((t.kind, t.id) for t in targets))
        if not ts:
            return []
        return await self._bindings(or_(*(and_(_B.target_kind == k, _B.target_id == i) for k, i in ts)), by_target=True)

    async def for_asset(self, asset_id: MediaAssetId) -> list[MediaBinding]:
        return await self._bindings(MediaBindingEntity.asset_id == asset_id)

    async def for_world(self, world_id: WorldId) -> list[MediaBinding]:
        return await self._bindings(MediaBindingEntity.world_id == world_id)


# ====================================================================== style presets
class SqlStylePresetRepository(BaseEntityRepository[MediaStylePresetEntity]):
    async def _presets(self, *conds: ColumnElement[bool]) -> list[StylePreset]:
        rows = await self._execute(
            select(_S).where(*conds).order_by(_S.created_at, _S.id).execution_options(populate_existing=True)
        )
        return [e.to_domain() for e in rows.scalars()]

    async def add(self, p: StylePreset) -> None:
        await self._add_entity(MediaStylePresetEntity.from_domain(p))
        logger.debug("style preset row inserted id=%s world=%s", p.id, p.world_id)

    async def get(self, preset_id: StylePresetId) -> StylePreset | None:
        found = await self._presets(MediaStylePresetEntity.id == preset_id)
        return found[0] if found else None

    async def update(self, p: StylePreset) -> None:
        await self._execute(
            update(MediaStylePresetEntity)
            .where(MediaStylePresetEntity.id == p.id)
            .values(name=p.name, data=p, updated_at=p.updated_at)
            .execution_options(synchronize_session=False)
        )

    async def delete(self, preset_id: StylePresetId) -> None:
        await self._delete_by_id(preset_id)

    async def set_default(self, world_id: WorldId, preset_id: StylePresetId | None) -> None:
        await self._execute(
            update(_S)
            .where(_S.world_id == world_id, _S.is_default.is_(True))
            .values(is_default=False)
            .execution_options(synchronize_session=False)
        )
        if preset_id is not None:
            await self._execute(
                update(_S)
                .where(_S.id == preset_id, _S.world_id == world_id)
                .values(is_default=True, updated_at=get_clock().now())
                .execution_options(synchronize_session=False)
            )
        logger.debug("default style preset world=%s → %s", world_id, preset_id)

    async def default_for(self, world_id: WorldId) -> StylePreset | None:
        found = await self._presets(_S.world_id == world_id, _S.is_default.is_(True))
        return found[0] if found else None

    # 放在类末尾：方法名 ``list`` 会遮住类体里后续注解中的内置 ``list``
    async def list(self, world_id: WorldId) -> list[StylePreset]:
        return await self._presets(MediaStylePresetEntity.world_id == world_id)


# ====================================================================== generation jobs
def _manual_generation() -> ColumnElement[bool]:
    """素材面板发起的作业（稿纸配音的作业 ``origin = voice_line`` 不进生成记录列表；旧行无此键）。"""
    origin = func.json_extract(literal_column("media_generations.data_json"), "$.origin")
    return or_(origin.is_(None), origin != "voice_line")


class SqlGenerationJobRepository(BaseEntityRepository[MediaGenerationEntity]):
    async def _jobs(
        self, *conds: ColumnElement[bool], limit: int | None = None, newest_first: bool = False
    ) -> list[GenerationJob]:
        stmt = select(_G).where(*conds).order_by(_G.id.desc() if newest_first else _G.id)
        if limit is not None:
            stmt = stmt.limit(limit)
        rows = await self._execute(stmt.execution_options(populate_existing=True))
        return [e.to_domain() for e in rows.scalars()]

    async def add(self, job: GenerationJob) -> None:
        await self._add_entity(MediaGenerationEntity.from_domain(job))
        logger.debug("generation job row inserted id=%s world=%s", job.id, job.world_id)

    async def get(self, job_id: GenerationId) -> GenerationJob | None:
        found = await self._jobs(MediaGenerationEntity.id == job_id)
        return found[0] if found else None

    async def update(self, job: GenerationJob) -> None:
        await self._execute(
            update(MediaGenerationEntity)
            .where(MediaGenerationEntity.id == job.id)
            .values(status=job.status, data=job, updated_at=job.updated_at)
            .execution_options(synchronize_session=False)
        )

    async def active_count(self, world_id: WorldId) -> int:
        """世界的活动作业数；稿纸配音的作业按剧本逐条串行，不占这个上限。"""
        rows = await self._execute(
            select(func.count()).where(
                _G.world_id == world_id, _G.status.in_(sorted(ACTIVE_STATUSES)), _manual_generation()
            )
        )
        return rows.scalar_one()

    async def active(self) -> list[GenerationJob]:
        return await self._jobs(MediaGenerationEntity.status.in_(sorted(ACTIVE_STATUSES)))

    # 放在类末尾：方法名 ``list`` 会遮住类体里后续注解中的内置 ``list``
    async def list(
        self, world_id: WorldId, *, status: str | None = None, cursor: str | None = None, limit: int = 50
    ) -> Page[GenerationJob]:
        conds: list[ColumnElement[bool]] = [_G.world_id == world_id, _manual_generation()]
        if status:
            conds.append(_G.status == status)
        after = decode_cursor(cursor, "gen")
        if after:
            conds.append(_G.id < after)
        items = await self._jobs(*conds, limit=limit + 1, newest_first=True)
        return paginate(items, limit, _job_id)


# ====================================================================== voice profiles
class SqlVoiceProfileRepository(BaseEntityRepository[MediaVoiceProfileEntity]):
    async def _profiles(self, *conds: ColumnElement[bool]) -> list[VoiceProfile]:
        rows = await self._execute(
            select(_VP).where(*conds).order_by(_VP.created_at, _VP.id).execution_options(populate_existing=True)
        )
        return [e.to_domain() for e in rows.scalars()]

    async def get(self, profile_id: VoiceProfileId) -> VoiceProfile | None:
        found = await self._profiles(_VP.id == profile_id)
        return found[0] if found else None

    async def for_target(self, world_id: WorldId, entity_id: EntityId | None) -> VoiceProfile | None:
        found = await self._profiles(_VP.world_id == world_id, _VP.target_key == (entity_id or NARRATOR))
        return found[0] if found else None

    async def save(self, p: VoiceProfile) -> None:
        if await self._get_entity(p.id) is None:
            await self._add_entity(MediaVoiceProfileEntity.from_domain(p))
            logger.debug("voice profile row inserted id=%s world=%s", p.id, p.world_id)
            return
        await self._execute(
            update(_VP)
            .where(_VP.id == p.id)
            .values(data=p, sample_asset_id=p.sample_asset_id, updated_at=p.updated_at)
            .execution_options(synchronize_session=False)
        )

    async def delete(self, profile_id: VoiceProfileId) -> None:
        await self._delete_by_id(profile_id)

    # 放在类末尾：方法名 ``list`` 会遮住类体里后续注解中的内置 ``list``
    async def list(self, world_id: WorldId) -> list[VoiceProfile]:
        return await self._profiles(_VP.world_id == world_id)


# ====================================================================== voice lines
class SqlVoiceLineRepository(BaseEntityRepository[MediaVoiceLineEntity]):
    async def _lines(self, stmt: Select[MediaVoiceLineEntity]) -> list[VoiceLine]:
        rows = await self._execute(stmt.execution_options(populate_existing=True))
        return [e.to_domain() for e in rows.scalars()]

    async def get(self, event_id: EventId) -> VoiceLine | None:
        found = await self._lines(select(_VL).where(_VL.event_id == event_id))
        return found[0] if found else None

    async def by_events(self, event_ids: Iterable[EventId]) -> dict[EventId, VoiceLine]:
        ids = list(dict.fromkeys(event_ids))
        if not ids:
            return {}
        return {line.event_id: line for line in await self._lines(select(_VL).where(_VL.event_id.in_(ids)))}

    async def save(self, line: VoiceLine) -> None:
        if await self._get_entity(line.event_id) is None:
            await self._add_entity(MediaVoiceLineEntity.from_domain(line))
            return
        await self._execute(
            update(_VL)
            .where(_VL.event_id == line.event_id)
            .values(status=line.status, data=line, asset_id=line.asset_id, updated_at=line.updated_at)
            .execution_options(synchronize_session=False)
        )

    async def next_queued(self, channel_id: ChannelId) -> VoiceLine | None:
        found = await self._lines(
            select(_VL)
            .join(EventEntity, EventEntity.id == _VL.event_id)
            .where(_VL.channel_id == channel_id, _VL.status == "queued")
            .order_by(_VL.act_id, EventEntity.seq)
            .limit(1)
        )
        return found[0] if found else None

    async def by_status(self, statuses: Iterable[str], *, channel_id: ChannelId | None = None) -> list[VoiceLine]:
        conds: list[ColumnElement[bool]] = [_VL.status.in_(sorted(set(statuses)))]
        if channel_id is not None:
            conds.append(_VL.channel_id == channel_id)
        return await self._lines(select(_VL).where(*conds).order_by(_VL.act_id, _VL.event_id))

    async def channels_with_queued(self) -> list[ChannelId]:
        rows = await self._execute(select(_VL.channel_id).where(_VL.status == "queued").distinct())
        return [ChannelId(r) for r in rows.scalars()]


__all__ = [
    "SqlGenerationJobRepository",
    "SqlMediaAssetRepository",
    "SqlMediaBindingRepository",
    "SqlStylePresetRepository",
    "SqlVoiceLineRepository",
    "SqlVoiceProfileRepository",
]
