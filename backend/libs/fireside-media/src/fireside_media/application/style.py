"""StylePresetService：画风 CRUD + set_default（19-media.md §2.3）。"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.ids import new_style_preset_id

from fireside_media.domain.ports import MediaRepos
from fireside_media.domain.style import STYLE_PATCH_FIELDS, StylePreset

logger = logging.getLogger(__name__)


async def _check_refs(repos: MediaRepos, world_id: str, ids: Sequence[str]) -> tuple[str, ...]:
    out = tuple(dict.fromkeys(ids))
    for aid in out:
        a = await repos.media_assets.get(aid)
        if a is None or a.world_id != world_id:
            raise ValidationError("参考图必须是本世界的素材", {"asset_id": aid})
        if a.kind != "image":
            raise ValidationError("参考图必须是图片", {"asset_id": aid, "kind": a.kind})
        if a.role != "reference":
            logger.warning("style reference asset=%s has role=%s (expected reference)", aid, a.role)
    return out


def _check_options(options: Any) -> dict[str, Any]:
    if options is None:
        return {}
    if not isinstance(options, Mapping):
        raise ValidationError("缺省参数应为对象", {"options": options})
    return dict(options)


async def get_style_preset(repos: MediaRepos, preset_id: str) -> StylePreset:
    p = await repos.style_presets.get(preset_id)
    if p is None:
        raise NotFound("style_preset", preset_id, "画风不存在")
    return p


async def list_style_presets(repos: MediaRepos, world_id: str) -> list[StylePreset]:
    return list(await repos.style_presets.list(world_id))


async def default_style(repos: MediaRepos, world_id: str) -> StylePreset | None:
    return await repos.style_presets.default_for(world_id)


async def create_style_preset(
    repos: MediaRepos,
    world_id: str,
    *,
    name: str,
    prompt_prefix: str = "",
    prompt_suffix: str = "",
    negative: str | None = None,
    model: str | None = None,
    options: Mapping[str, Any] | None = None,
    reference_asset_ids: Sequence[str] = (),
    is_default: bool = False,
) -> StylePreset:
    if await repos.worlds.get(world_id) is None:
        raise NotFound("world", world_id, "世界不存在")
    if not name.strip():
        raise ValidationError("画风需要一个名字")
    now = repos.clock.now()
    p = StylePreset(
        id=new_style_preset_id(),
        world_id=world_id,
        name=name.strip(),
        prompt_prefix=prompt_prefix or "",
        prompt_suffix=prompt_suffix or "",
        negative=negative or None,
        model=model or None,
        options=_check_options(options),
        reference_asset_ids=await _check_refs(repos, world_id, reference_asset_ids),
        is_default=False,
        created_at=now,
        updated_at=now,
    )
    await repos.style_presets.add(p)
    logger.info("style preset created id=%s world=%s name=%r", p.id, world_id, p.name)
    if is_default:
        await set_default_style(repos, world_id, p.id)
        p = replace(p, is_default=True)
    return p


async def update_style_preset(repos: MediaRepos, preset_id: str, patch: Mapping[str, Any]) -> StylePreset:
    p = await get_style_preset(repos, preset_id)
    bad = sorted(set(patch) - STYLE_PATCH_FIELDS)
    if bad:
        raise ValidationError("这些字段不能修改", {"fields": bad})
    changes: dict[str, Any] = {}
    if "name" in patch:
        name = str(patch["name"] or "").strip()
        if not name:
            raise ValidationError("画风需要一个名字")
        changes["name"] = name
    for key in ("prompt_prefix", "prompt_suffix"):
        if key in patch:
            changes[key] = str(patch[key] or "")
    for key in ("negative", "model"):
        if key in patch:
            changes[key] = patch[key] or None
    if "options" in patch:
        changes["options"] = _check_options(patch["options"])
    if "reference_asset_ids" in patch:
        changes["reference_asset_ids"] = await _check_refs(repos, p.world_id, list(patch["reference_asset_ids"] or ()))
    out = replace(p, **changes, updated_at=repos.clock.now())
    await repos.style_presets.update(out)
    logger.info("style preset updated id=%s fields=%s", preset_id, sorted(patch))
    return out


async def delete_style_preset(repos: MediaRepos, preset_id: str) -> None:
    p = await get_style_preset(repos, preset_id)
    await repos.style_presets.delete(preset_id)
    logger.info("style preset deleted id=%s world=%s", preset_id, p.world_id)


async def set_default_style(repos: MediaRepos, world_id: str, preset_id: str | None) -> StylePreset | None:
    """每世界至多一个缺省；``preset_id=None`` 清除缺省。"""
    p = None
    if preset_id is not None:
        p = await get_style_preset(repos, preset_id)
        if p.world_id != world_id:
            raise ValidationError("画风不属于这个世界", {"style_preset_id": preset_id, "world_id": world_id})
    await repos.style_presets.set_default(world_id, preset_id)
    logger.info("default style set world=%s preset=%s", world_id, preset_id)
    return replace(p, is_default=True) if p else None


__all__ = [
    "create_style_preset",
    "default_style",
    "delete_style_preset",
    "get_style_preset",
    "list_style_presets",
    "set_default_style",
    "update_style_preset",
]
