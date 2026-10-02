"""ComposePrompt（19-media.md §4.4）：从设定组装描述；``polish=False`` 时 0 次模型调用（AC-MED-06）。

``polish=True`` 时调用一次 ``llm.Gateway``（``await gateway.call``，purpose=media_prompt）。模型调用不得发生在
写事务内：组合根以只读路径（不加 ``@transaction``）调用本用例；文本网关会在写事务里直接报错。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace

from fireside_kernel.errors import NotFound, ValidationError
from fireside_llm.types import CallContext, Message
from fireside_world.application.queries import effective_facts_query
from fireside_world.domain.model import Fact
from pydantic import BaseModel, Field

from fireside_media.application.common import world_view
from fireside_media.application.style import default_style, get_style_preset
from fireside_media.config import MediaConfig
from fireside_media.domain.generation import PURPOSES, PromptDraft
from fireside_media.domain.ports import MediaRepos, TextGateway
from fireside_media.domain.prompt import ComposeSource, PromptComposer, SceneContext
from fireside_media.domain.style import StylePreset
from fireside_media.templates import zh_cn as tpl

logger = logging.getLogger(__name__)

_DEFAULT_CONFIG = MediaConfig()
_COMPOSER = PromptComposer()


class PolishedPrompt(BaseModel):
    """polish 的受限输出 schema。"""

    text: str = Field(min_length=1, max_length=2000)


async def resolve_style(repos: MediaRepos, world_id: str, style_preset_id: str | None) -> StylePreset | None:
    if style_preset_id:
        s = await get_style_preset(repos, style_preset_id)
        if s.world_id != world_id:
            raise ValidationError("画风不属于这个世界", {"style_preset_id": style_preset_id})
        return s
    return await default_style(repos, world_id)


async def scene_context(repos: MediaRepos, act_id: str) -> tuple[SceneContext, str]:
    """幕的舞台信息（作者侧）。返回 (SceneContext, channel_id)。"""
    from fireside_media.application.bindings import _place_entity_id

    act = await repos.acts.get(act_id)
    if act is None:
        raise NotFound("act", act_id, "这一幕不存在")
    ch = await repos.channels.get(act.channel_id)
    world_id = ch.world_id if ch else None
    scene = act.scene
    present_ids: list[str] = []
    seat_ids = await repos.act_records.present_seat_ids(act_id) or []
    if seat_ids:
        present_ids = [s.entity_id for s in await repos.seats.by_ids(seat_ids) if s.entity_id]
    names = tuple(e.name for e in await repos.entities.by_ids(present_ids))
    direction = await repos.act_records.direction_text(act_id)
    gist = None
    if direction:
        gist = direction.strip().split("。")[0][:40]
    place = scene.place if scene else None
    place_id = await _place_entity_id(repos, world_id, place) if world_id else None
    if place and place.startswith("ent_") and place_id:
        e = await repos.entities.get(place_id)
        place = e.name if e else place
    ctx = SceneContext(
        act_id=act_id,
        place=place,
        time=scene.time if scene else None,
        setting=scene.setting if scene else None,
        place_entity_id=place_id,
        present_entity_ids=tuple(present_ids),
        present_names=names,
        direction_gist=gist,
    )
    return ctx, act.channel_id


async def _candidate_facts(
    repos: MediaRepos, world_id: str, channel_id: str | None, act_id: str | None, include: Sequence[str]
) -> list[Fact]:
    """该视角下的有效设定 + 作者显式勾选的设定（须属本世界）。"""
    candidates = list(await effective_facts_query(world_view(repos), world_id, channel_id, act_id))
    if include:
        have = {f.id for f in candidates}
        for f in await repos.facts.by_ids([i for i in include if i not in have]):
            if f.world_id != world_id:
                raise ValidationError("勾选的设定不属于这个世界", {"fact_id": f.id})
            candidates.append(f)
    return candidates


async def compose_prompt(
    repos: MediaRepos,
    *,
    world_id: str,
    purpose: str,
    entity_id: str | None = None,
    act_id: str | None = None,
    text: str | None = None,
    style_preset_id: str | None = None,
    include_fact_ids: Sequence[str] = (),
    polish: bool = False,
    gateway: TextGateway | None = None,
    config: MediaConfig = _DEFAULT_CONFIG,
) -> PromptDraft:
    logger.info(
        "compose_prompt world=%s purpose=%s entity=%s act=%s polish=%s", world_id, purpose, entity_id, act_id, polish
    )
    if purpose not in PURPOSES:
        raise ValidationError("生成用途不正确", {"purpose": purpose, "allowed": sorted(PURPOSES)})
    world = await repos.worlds.get(world_id)
    if world is None:
        raise NotFound("world", world_id, "世界不存在")
    style = await resolve_style(repos, world_id, style_preset_id)
    entity = None
    if entity_id:
        entity = await repos.entities.get(entity_id)
        if entity is None or entity.world_id != world_id:
            raise NotFound("entity", entity_id, "实体不存在")
    scene = None
    channel_id = None
    if act_id:
        scene, channel_id = await scene_context(repos, act_id)
    include = tuple(dict.fromkeys(include_fact_ids))
    candidates = await _candidate_facts(repos, world_id, channel_id, act_id, include)
    source = ComposeSource(
        world=world, entity=entity, facts=tuple(candidates), scene=scene, text=text, include_fact_ids=include
    )
    draft = _COMPOSER.compose(purpose, source, style)
    if not polish:
        logger.info("prompt composed world=%s purpose=%s len=%d llm_calls=0", world_id, purpose, len(draft.text))
        return draft
    if gateway is None:
        raise ValidationError("没有可用的文本模型来润色描述")
    draft = await polish_draft(gateway, draft, purpose=purpose, world_id=world_id, act_id=act_id, config=config)
    return draft


async def polish_draft(
    gateway: TextGateway,
    draft: PromptDraft,
    *,
    purpose: str,
    world_id: str | None,
    act_id: str | None = None,
    job_id: str | None = None,
    config: MediaConfig = _DEFAULT_CONFIG,
) -> PromptDraft:
    """一次 ``media_prompt`` 调用：改写为面向生成模型的描述，不新增设定。"""
    messages = [
        Message(role="system", content=tpl.POLISH_SYSTEM),
        Message(role="user", content=tpl.POLISH_USER.format(purpose=tpl.HEAD.get(purpose, purpose), text=draft.text)),
    ]
    ctx = CallContext(world_id=world_id, act_id=act_id, job_id=job_id)
    logger.info("polishing media prompt world=%s purpose=%s len=%d", world_id, purpose, len(draft.text))
    out, _usage = await gateway.call(
        "media_prompt", messages, ctx=ctx, output_schema=PolishedPrompt, max_tokens=config.polish_max_tokens
    )
    polished = out.text if isinstance(out, PolishedPrompt) else str(getattr(out, "text", out))
    polished = polished.strip() or draft.text
    logger.info("prompt polished world=%s purpose=%s len %d → %d", world_id, purpose, len(draft.text), len(polished))
    return replace(draft, text=polished, polished=True, llm_calls=draft.llm_calls + 1)


__all__ = ["PolishedPrompt", "compose_prompt", "polish_draft", "resolve_style", "scene_context"]
