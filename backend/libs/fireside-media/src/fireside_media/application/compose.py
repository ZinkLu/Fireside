"""ComposePrompt（19-media.md §4.4）：从设定组装描述；``polish=False`` 时 0 次模型调用（AC-MED-06）。

``polish=True`` 时调用一次 ``llm.Gateway``（``await gateway.call``，purpose=media_prompt）。模型调用不得发生在
写事务内：组合根以只读路径（不加 ``@transaction``）调用本用例；文本网关会在写事务里直接报错。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.ids import ActId, ChannelId, EntityId, FactId, GenerationId, StylePresetId, WorldId
from fireside_llm.types import CallContext, Message
from fireside_world.domain.model import Fact
from fireside_world.domain.ports import EntityRepository, FactRepository, WorldRepository
from pydantic import BaseModel, Field

from fireside_media.config import MediaConfig
from fireside_media.domain.generation import PURPOSES, PromptDraft
from fireside_media.domain.ports import (
    MediaActReader,
    MediaActRecordReader,
    MediaChannelReader,
    MediaSeatReader,
    TextGateway,
)
from fireside_media.domain.prompt import ComposeSource, PromptComposer, SceneContext
from fireside_media.domain.style import StylePreset
from fireside_media.templates import zh_cn as tpl

if TYPE_CHECKING:
    from fireside_world.application.queries import WorldQueryService

    from fireside_media.application.bindings import MediaBindingService
    from fireside_media.application.style import StylePresetService

logger = logging.getLogger(__name__)
_COMPOSER = PromptComposer()


class PolishedPrompt(BaseModel):
    """polish 的受限输出 schema。"""

    text: str = Field(min_length=1, max_length=2000)


class MediaComposeService(BaseService):
    """从设定组装描述；``polish=True`` 时经文本网关润色一次。"""

    acts: MediaActReader
    act_records: MediaActRecordReader
    channels: MediaChannelReader
    seats: MediaSeatReader
    entities: EntityRepository
    facts: FactRepository
    worlds: WorldRepository
    text_gateway: TextGateway
    config: MediaConfig
    media_binding_service: MediaBindingService
    style_preset_service: StylePresetService
    world_query_service: WorldQueryService

    async def resolve_style(self, world_id: WorldId, style_preset_id: StylePresetId | None) -> StylePreset | None:
        if style_preset_id:
            s = await self.style_preset_service.get_style_preset(style_preset_id)
            if s.world_id != world_id:
                raise ValidationError("画风不属于这个世界", {"style_preset_id": style_preset_id})
            return s
        return await self.style_preset_service.default_style(world_id)

    async def scene_context(self, act_id: ActId) -> tuple[SceneContext, ChannelId]:
        """幕的舞台信息（作者侧）。返回 (SceneContext, channel_id)。"""
        act = await self.acts.get(act_id)
        if act is None:
            raise NotFound("act", act_id, "这一幕不存在")
        ch = await self.channels.get(act.channel_id)
        world_id = ch.world_id if ch else None
        scene = act.scene
        present_ids: list[EntityId] = []
        seat_ids = await self.act_records.present_seat_ids(act_id) or []
        if seat_ids:
            present_ids = [s.entity_id for s in await self.seats.by_ids(seat_ids) if s.entity_id]
        names = tuple(e.name for e in await self.entities.by_ids(present_ids))
        direction = await self.act_records.direction_text(act_id)
        gist = None
        if direction:
            gist = direction.strip().split("。")[0][:40]
        place = scene.place if scene else None
        place_id = await self.media_binding_service._place_entity_id(world_id, place) if world_id else None
        if place and place.startswith("ent_") and place_id:
            e = await self.entities.get(place_id)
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
        self, world_id: WorldId, channel_id: ChannelId | None, act_id: ActId | None, include: Sequence[FactId]
    ) -> list[Fact]:
        """该视角下的有效设定 + 作者显式勾选的设定（须属本世界）。"""
        candidates = list(await self.world_query_service.effective_facts_query(world_id, channel_id, act_id))
        if include:
            have = {f.id for f in candidates}
            for f in await self.facts.by_ids([i for i in include if i not in have]):
                if f.world_id != world_id:
                    raise ValidationError("勾选的设定不属于这个世界", {"fact_id": f.id})
                candidates.append(f)
        return candidates

    async def compose_prompt(
        self,
        *,
        world_id: WorldId,
        purpose: str,
        entity_id: EntityId | None = None,
        act_id: ActId | None = None,
        text: str | None = None,
        style_preset_id: StylePresetId | None = None,
        include_fact_ids: Sequence[FactId] = (),
        polish: bool = False,
    ) -> PromptDraft:
        logger.info(
            "compose_prompt world=%s purpose=%s entity=%s act=%s polish=%s",
            world_id,
            purpose,
            entity_id,
            act_id,
            polish,
        )
        if purpose not in PURPOSES:
            raise ValidationError("生成用途不正确", {"purpose": purpose, "allowed": sorted(PURPOSES)})
        world = await self.worlds.get(world_id)
        if world is None:
            raise NotFound("world", world_id, "世界不存在")
        style = await self.resolve_style(world_id, style_preset_id)
        entity = None
        if entity_id:
            entity = await self.entities.get(entity_id)
            if entity is None or entity.world_id != world_id:
                raise NotFound("entity", entity_id, "实体不存在")
        scene = None
        channel_id = None
        if act_id:
            scene, channel_id = await self.scene_context(act_id)
        include = tuple(dict.fromkeys(include_fact_ids))
        candidates = await self._candidate_facts(world_id, channel_id, act_id, include)
        source = ComposeSource(
            world=world, entity=entity, facts=tuple(candidates), scene=scene, text=text, include_fact_ids=include
        )
        draft = _COMPOSER.compose(purpose, source, style)
        if not polish:
            logger.info("prompt composed world=%s purpose=%s len=%d llm_calls=0", world_id, purpose, len(draft.text))
            return draft
        return await self.polish_draft(draft, purpose=purpose, world_id=world_id, act_id=act_id)

    async def polish_draft(
        self,
        draft: PromptDraft,
        *,
        purpose: str,
        world_id: WorldId | None,
        act_id: ActId | None = None,
        job_id: GenerationId | None = None,
    ) -> PromptDraft:
        """一次 ``media_prompt`` 调用：改写为面向生成模型的描述，不新增设定。"""
        messages = [
            Message(role="system", content=tpl.POLISH_SYSTEM),
            Message(
                role="user", content=tpl.POLISH_USER.format(purpose=tpl.HEAD.get(purpose, purpose), text=draft.text)
            ),
        ]
        ctx = CallContext(world_id=world_id, act_id=act_id, job_id=job_id)
        logger.info("polishing media prompt world=%s purpose=%s len=%d", world_id, purpose, len(draft.text))
        out, _usage = await self.text_gateway.call(
            "media_prompt", messages, ctx=ctx, output_schema=PolishedPrompt, max_tokens=self.config.polish_max_tokens
        )
        polished = out.text if isinstance(out, PolishedPrompt) else str(getattr(out, "text", out))
        polished = polished.strip() or draft.text
        logger.info(
            "prompt polished world=%s purpose=%s len %d → %d", world_id, purpose, len(draft.text), len(polished)
        )
        return replace(draft, text=polished, polished=True, llm_calls=draft.llm_calls + 1)


__all__ = ["MediaComposeService", "PolishedPrompt"]
