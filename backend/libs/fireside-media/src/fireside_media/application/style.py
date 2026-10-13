"""StylePresetService：画风 CRUD + set_default（19-media.md §2.3）。"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any  # Any：仅开放 JSON 载荷

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.ids import MediaAssetId, StylePresetId, WorldId, new_style_preset_id
from fireside_world.domain.ports import WorldRepository

from fireside_media.domain.ports import MediaAssetRepository, StylePresetRepository
from fireside_media.domain.style import STYLE_PATCH_FIELDS, StylePreset

logger = logging.getLogger(__name__)


def _check_options(options: object) -> dict[str, Any]:
    # 画风缺省参数是透传给生成网关的开放 JSON 对象（键随模型而变），与 ``StylePreset.options`` 同型
    if options is None:
        return {}
    if not isinstance(options, Mapping):
        raise ValidationError("默认参数应为对象", {"options": options})
    return {str(k): v for k, v in options.items()}


def _asset_ids(value: object) -> list[MediaAssetId]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise ValidationError("参考图应为列表", {"reference_asset_ids": value})
    return [MediaAssetId(str(v)) for v in value]


def _opt_str(value: object) -> str | None:
    return str(value) if value else None


class StylePresetService(BaseService):
    """画风 CRUD + 每世界的缺省画风。"""

    clock: Clock
    media_assets: MediaAssetRepository
    style_presets: StylePresetRepository
    worlds: WorldRepository

    async def _check_refs(self, world_id: WorldId, ids: Sequence[MediaAssetId]) -> tuple[MediaAssetId, ...]:
        out = tuple(dict.fromkeys(ids))
        for aid in out:
            a = await self.media_assets.get(aid)
            if a is None or a.world_id != world_id:
                raise ValidationError("参考图必须是本世界的素材", {"asset_id": aid})
            if a.kind != "image":
                raise ValidationError("参考图必须是图片", {"asset_id": aid, "kind": a.kind})
            if a.role != "reference":
                logger.warning("style reference asset=%s has role=%s (expected reference)", aid, a.role)
        return out

    async def get_style_preset(self, preset_id: StylePresetId) -> StylePreset:
        p = await self.style_presets.get(preset_id)
        if p is None:
            raise NotFound("style_preset", preset_id, "画风不存在")
        return p

    async def list_style_presets(self, world_id: WorldId) -> list[StylePreset]:
        return list(await self.style_presets.list(world_id))

    async def default_style(self, world_id: WorldId) -> StylePreset | None:
        return await self.style_presets.default_for(world_id)

    async def create_style_preset(
        self,
        world_id: WorldId,
        *,
        name: str,
        prompt_prefix: str = "",
        prompt_suffix: str = "",
        negative: str | None = None,
        model: str | None = None,
        options: Mapping[str, object] | None = None,
        reference_asset_ids: Sequence[MediaAssetId] = (),
        is_default: bool = False,
    ) -> StylePreset:
        if await self.worlds.get(world_id) is None:
            raise NotFound("world", world_id, "世界不存在")
        if not name.strip():
            raise ValidationError("画风需要一个名字")
        now = self.clock.now()
        p = StylePreset(
            id=new_style_preset_id(),
            world_id=world_id,
            name=name.strip(),
            prompt_prefix=prompt_prefix or "",
            prompt_suffix=prompt_suffix or "",
            negative=negative or None,
            model=model or None,
            options=_check_options(options),
            reference_asset_ids=await self._check_refs(world_id, reference_asset_ids),
            is_default=False,
            created_at=now,
            updated_at=now,
        )
        await self.style_presets.add(p)
        logger.info("style preset created id=%s world=%s name=%r", p.id, world_id, p.name)
        if is_default:
            await self.set_default_style(world_id, p.id)
            p = replace(p, is_default=True)
        return p

    async def update_style_preset(self, preset_id: StylePresetId, patch: Mapping[str, object]) -> StylePreset:
        """``patch`` 是部分更新（键存在 = 要改），形状由 REST 层的请求体决定。"""
        p = await self.get_style_preset(preset_id)
        bad = sorted(set(patch) - STYLE_PATCH_FIELDS)
        if bad:
            raise ValidationError("这些字段不能修改", {"fields": bad})
        out = p
        if "name" in patch:
            name = str(patch["name"] or "").strip()
            if not name:
                raise ValidationError("画风需要一个名字")
            out = replace(out, name=name)
        if "prompt_prefix" in patch:
            out = replace(out, prompt_prefix=str(patch["prompt_prefix"] or ""))
        if "prompt_suffix" in patch:
            out = replace(out, prompt_suffix=str(patch["prompt_suffix"] or ""))
        if "negative" in patch:
            out = replace(out, negative=_opt_str(patch["negative"]))
        if "model" in patch:
            out = replace(out, model=_opt_str(patch["model"]))
        if "options" in patch:
            out = replace(out, options=_check_options(patch["options"]))
        if "reference_asset_ids" in patch:
            refs = await self._check_refs(p.world_id, _asset_ids(patch["reference_asset_ids"]))
            out = replace(out, reference_asset_ids=refs)
        out = replace(out, updated_at=self.clock.now())
        await self.style_presets.update(out)
        logger.info("style preset updated id=%s fields=%s", preset_id, sorted(patch))
        return out

    async def delete_style_preset(self, preset_id: StylePresetId) -> None:
        p = await self.get_style_preset(preset_id)
        await self.style_presets.delete(preset_id)
        logger.info("style preset deleted id=%s world=%s", preset_id, p.world_id)

    async def set_default_style(self, world_id: WorldId, preset_id: StylePresetId | None) -> StylePreset | None:
        """每世界至多一个缺省；``preset_id=None`` 清除缺省。"""
        p = None
        if preset_id is not None:
            p = await self.get_style_preset(preset_id)
            if p.world_id != world_id:
                raise ValidationError("画风不属于这个世界", {"style_preset_id": preset_id, "world_id": world_id})
        await self.style_presets.set_default(world_id, preset_id)
        logger.info("default style set world=%s preset=%s", world_id, preset_id)
        return replace(p, is_default=True) if p else None


__all__ = ["StylePresetService"]
