"""绑定与槽位解析（19-media.md §2.2 / §4.7）。

绑定是素材上下文的元数据：绑定到已定稿的幕也允许，不触碰 acts / events 的任何列（INV-6）。
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.events import EventCollector, MediaBindingChanged
from fireside_kernel.ids import ActId, BindingId, ChannelId, EntityId, FactId, MediaAssetId, WorldId, new_binding_id
from fireside_kernel.text import normalize_name
from fireside_world.domain.model import Knowledge
from fireside_world.domain.ports import EntityRepository, FactRepository, WorldRepository

from fireside_media.application.common import AUTHOR_VIEW, MediaView
from fireside_media.domain.asset import MediaAsset
from fireside_media.domain.binding import MediaBinding, Target, check_slot, default_knowledge, knowledge_from
from fireside_media.domain.ports import (
    MediaActReader,
    MediaAssetRepository,
    MediaBindingRepository,
    MediaChannelReader,
)
from fireside_media.domain.visibility import SlotView, resolve_slot, slot_chain

if TYPE_CHECKING:
    from fireside_media.application.common import MediaCommonService

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class BindResult:
    binding: MediaBinding
    replaced: MediaBinding | None = None


class MediaBindingService(BaseService):
    """绑定与槽位解析。"""

    clock: Clock
    collector: EventCollector
    acts: MediaActReader
    channels: MediaChannelReader
    entities: EntityRepository
    facts: FactRepository
    worlds: WorldRepository
    media_assets: MediaAssetRepository
    media_bindings: MediaBindingRepository
    media_common_service: MediaCommonService

    async def _act_world(self, act_id: ActId) -> tuple[WorldId, object]:
        a = await self.acts.get(act_id)
        if a is None:
            raise NotFound("act", act_id, "这一幕不存在")
        c = await self.channels.get(a.channel_id)
        if c is None:
            raise NotFound("channel", a.channel_id, "剧本不存在")
        return c.world_id, a

    async def target_world(self, target: Target) -> tuple[WorldId, object]:
        """解析目标所属世界；目标不存在 → ``E_NOT_FOUND``。返回 (world_id, 目标对象)。"""
        k, tid = target.kind, target.id
        if k == "world":
            w = await self.worlds.get(WorldId(tid))
            if w is None:
                raise NotFound("world", tid, "世界不存在")
            return w.id, w
        if k == "entity":
            e = await self.entities.get(EntityId(tid))
            if e is None:
                raise NotFound("entity", tid, "实体不存在")
            return e.world_id, e
        if k == "channel":
            c = await self.channels.get(ChannelId(tid))
            if c is None:
                raise NotFound("channel", tid, "剧本不存在")
            return c.world_id, c
        if k == "act":
            return await self._act_world(ActId(tid))
        f = await self.facts.get(FactId(tid))
        if f is None:
            raise NotFound("fact", tid, "设定不存在")
        return f.world_id, f

    async def validate_knowledge(self, world_id: WorldId, k: Knowledge) -> Knowledge:
        """与 ``world.PatchKnowledge`` 同规则：common ⇒ known_by 空；secret ⇒ 皆为本世界人物。"""
        if k.scope == "common":
            if k.known_by:
                raise ValidationError("公共知识不需要列出知晓者", {"known_by": list(k.known_by)})
            return k
        known = tuple(dict.fromkeys(k.known_by))
        for eid in known:
            e = await self.entities.get(eid)
            if e is None or e.world_id != world_id or e.kind != "character":
                raise ValidationError("知晓者必须是本世界的人物", {"entity_id": eid})
        return replace(k, known_by=known)

    async def check_binding(self, asset: MediaAsset | None, target: Target, slot: str) -> WorldId:
        """组合 + 归属校验；返回目标所属世界 id。"""
        world_id, obj = await self.target_world(target)
        entity_kind = getattr(obj, "kind", None) if target.kind == "entity" else None
        check_slot(target, slot, entity_kind=entity_kind, media_kind=asset.kind if asset else None)
        if asset is not None and asset.world_id != world_id:
            raise ValidationError(
                "素材与绑定目标不在同一个世界", {"asset_world_id": asset.world_id, "target_world_id": world_id}
            )
        return world_id

    async def bind(
        self,
        *,
        asset_id: MediaAssetId,
        target: Target | str | Mapping[str, object],
        slot: str,
        knowledge: Knowledge | Mapping[str, object] | None = None,
        sort_order: int = 0,
    ) -> BindResult:
        t = Target.parse(target)
        asset = await self.media_common_service.get_asset_or_404(asset_id)
        world_id = await self.check_binding(asset, t, slot)
        k = knowledge_from(knowledge)
        if t.kind == "fact":
            if k is not None:
                raise ValidationError("插图继承设定的知晓范围，不能单独设置", {"target": str(t)})
        else:
            k = await self.validate_knowledge(world_id, k) if k is not None else default_knowledge(slot)
        now = self.clock.now()
        b = MediaBinding(
            id=new_binding_id(),
            world_id=world_id,
            asset_id=asset_id,
            target=t,
            slot=slot,  # type: ignore[arg-type]
            knowledge=k,
            sort_order=sort_order,
            created_at=now,
            updated_at=now,
        )
        replaced = await self.media_bindings.add(b)
        self.collector.collect(
            MediaBindingChanged(
                world_id=world_id,
                target_kind=t.kind,
                target_id=t.id,
                slot=slot,
                old_binding_id=replaced.id if replaced else None,
                new_binding_id=b.id,
                old_knowledge_scope=replaced.knowledge.scope if replaced and replaced.knowledge else None,
                old_known_by=replaced.knowledge.known_by if replaced and replaced.knowledge else (),
                new_knowledge_scope=b.knowledge.scope if b.knowledge else None,
                new_known_by=b.knowledge.known_by if b.knowledge else (),
            )
        )
        logger.info(
            "media bound binding=%s asset=%s target=%s slot=%s scope=%s replaced=%s",
            b.id,
            asset_id,
            t,
            slot,
            k.scope if k else "inherit",
            replaced.id if replaced else None,
        )
        return BindResult(binding=b, replaced=replaced)

    async def _get_binding(self, binding_id: BindingId) -> MediaBinding:
        b = await self.media_bindings.get(binding_id)
        if b is None:
            raise NotFound("binding", binding_id, "绑定不存在")
        return b

    async def unbind(self, binding_id: BindingId) -> MediaBinding:
        b = await self._get_binding(binding_id)
        await self.media_bindings.remove(binding_id)
        self.collector.collect(
            MediaBindingChanged(
                world_id=b.world_id,
                target_kind=b.target.kind,
                target_id=b.target.id,
                slot=b.slot,
                old_binding_id=b.id,
                new_binding_id=None,
                old_knowledge_scope=b.knowledge.scope if b.knowledge else None,
                old_known_by=b.knowledge.known_by if b.knowledge else (),
            )
        )
        logger.info("media unbound binding=%s asset=%s target=%s", b.id, b.asset_id, b.target)
        return b

    async def patch_binding_knowledge(
        self, binding_id: BindingId, knowledge: Knowledge | Mapping[str, object]
    ) -> MediaBinding:
        b = await self._get_binding(binding_id)
        if b.target.kind == "fact":
            raise ValidationError("插图继承设定的知晓范围，不能单独设置", {"binding_id": binding_id})
        k = knowledge_from(knowledge)
        if k is None:
            raise ValidationError("需要给出知晓范围")
        k = await self.validate_knowledge(b.world_id, k)
        out = await self.media_bindings.update_knowledge(binding_id, k)
        self.collector.collect(
            MediaBindingChanged(
                world_id=b.world_id,
                target_kind=b.target.kind,
                target_id=b.target.id,
                slot=b.slot,
                old_binding_id=b.id,
                new_binding_id=b.id,
                old_knowledge_scope=b.knowledge.scope if b.knowledge else None,
                old_known_by=b.knowledge.known_by if b.knowledge else (),
                new_knowledge_scope=out.knowledge.scope if out.knowledge else None,
                new_known_by=out.knowledge.known_by if out.knowledge else (),
            )
        )
        logger.info("binding knowledge patched binding=%s scope=%s known_by=%d", binding_id, k.scope, len(k.known_by))
        return out

    async def bindings_for(
        self, target: Target | str | Mapping[str, object], *, view: MediaView = AUTHOR_VIEW
    ) -> list[MediaBinding]:
        t = Target.parse(target)
        items = list(await self.media_bindings.for_target(t))
        if view.restricted:
            items = [b for b in items if b.target.kind == "fact" or b.visible_to(view.entity_id)]
        return items

    async def illustrations(self, fact_id: FactId, *, view: MediaView = AUTHOR_VIEW) -> list[MediaAsset]:
        """这条设定的插图；角色视图下该 fact 不在 facts_known → ``E_NOT_FOUND``。"""
        f = await self.facts.get(fact_id)
        if f is None:
            raise NotFound("fact", fact_id, "设定不存在")
        if view.restricted:
            lin = await self.media_common_service.lineage_for(view.act_id)
            known = await self.media_common_service.known_fact_ids(f.world_id, view.channel_id, lin, view.entity_id)
            if fact_id not in known:
                raise NotFound("fact", fact_id, "设定不存在")
        found = await self.media_bindings.for_target(Target(kind="fact", id=fact_id))
        bs = sorted(found, key=lambda b: (b.sort_order, b.id))
        by_id = {a.id: a for a in await self.media_assets.by_ids([b.asset_id for b in bs])}
        out = [by_id[b.asset_id] for b in bs if b.asset_id in by_id]
        return [a.redacted() for a in out] if view.restricted else out

    async def _place_entity_id(self, world_id: WorldId, place: str | None) -> EntityId | None:
        if not place:
            return None
        if place.startswith("ent_"):
            e = await self.entities.get(EntityId(place))
            return e.id if e is not None and e.world_id == world_id and e.kind == "place" else None
        want = normalize_name(place)
        for e in await self.entities.list(world_id, kind="place"):
            if want in {normalize_name(n) for n in (e.name, *e.aliases)}:
                return e.id
        return None

    async def resolve_slots(
        self,
        *,
        channel_id: ChannelId,
        act_id: ActId | None = None,
        as_entity: EntityId | None = None,
        view: MediaView | None = None,
    ) -> SlotView:
        """舞台一次取全：cover / scene / bgm / ambience（幕 > 地点 > 剧本 > 世界）。

        ``as_entity`` 或角色视图给出时，链上每一级先过 ``known()``，不知道的跳过。
        """
        c = await self.channels.get(channel_id)
        if c is None:
            raise NotFound("channel", channel_id, "剧本不存在")
        restricted = view.restricted if view is not None else as_entity is not None
        entity = as_entity if as_entity is not None else (view.entity_id if view is not None else None)
        place_id = None
        if act_id:
            act = await self.acts.get(act_id)
            if act is None or act.channel_id != channel_id:
                raise NotFound("act", act_id, "这一幕不存在")
            place_id = await self._place_entity_id(c.world_id, act.scene.place if act.scene else None)
        links = {
            link
            for s in ("cover", "scene", "bgm", "ambience")
            for link in slot_chain(
                s, world_id=c.world_id, channel_id=channel_id, act_id=act_id, place_entity_id=place_id
            )
            if link
        }
        targets = [Target(kind=k, id=i) for k, i in links]  # type: ignore[arg-type]
        by_target: dict[tuple[str, str], list[MediaBinding]] = {}
        for b in await self.media_bindings.for_targets(targets):
            by_target.setdefault((b.target.kind, b.target.id), []).append(b)
        resolved = {}
        for s in ("cover", "scene", "bgm", "ambience"):
            chain = slot_chain(s, world_id=c.world_id, channel_id=channel_id, act_id=act_id, place_entity_id=place_id)
            resolved[s] = resolve_slot(s, chain, by_target, as_entity=entity, author_view=not restricted)
        out = SlotView(**resolved)
        logger.debug(
            "resolve_slots channel=%s act=%s as=%s → %s",
            channel_id,
            act_id,
            entity,
            {k: (v.asset_id if v else None) for k, v in resolved.items()},
        )
        return out


__all__ = ["BindResult", "MediaBindingService"]
