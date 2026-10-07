"""素材可见性与槽位解析（19-media.md §4.6 / §4.7）——纯函数，输入由应用层查询提供。

规则只有一条，和 facts_known 一样：**知道的才看得见**（``Knowledge.knows``，D-051）。
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from fireside_kernel.ids import ActId, BindingId, ChannelId, EntityId, FactId, MediaAssetId, WorldId

from fireside_media.domain.binding import MediaBinding

logger = logging.getLogger(__name__)


def visible_asset_ids(
    *,
    avatar_refs: Iterable[str | None],
    bindings: Iterable[MediaBinding],
    entity_id: EntityId | None,
    channel_id: ChannelId | None,
    lineage: Collection[ActId],
    known_fact_ids: Collection[FactId],
) -> frozenset[MediaAssetId]:
    """V = 画像 ∪ {b | known(b.knowledge, entity) 且目标在本 channel / 血统内} ∪ {插图 | fact ∈ facts_known}。

    - ``avatar_refs``：本世界全部 active 实体的 ``avatar_ref``（画像恒 common）。
    - ``bindings``：本世界全部绑定。
    - ``lineage``：角色视图所在幕的血统（含该幕）；别条线上的幕绑定不相干。
    - ``known_fact_ids``：``facts_known(effective_facts(world, channel, lineage), entity)`` 的 id 集合。
    """
    lin = set(lineage)
    known_facts = set(known_fact_ids)
    v: set[MediaAssetId] = {MediaAssetId(a) for a in avatar_refs if a}
    for b in bindings:
        k = b.target.kind
        if k == "fact":
            if b.target.id in known_facts:
                v.add(b.asset_id)
            continue
        if k == "channel" and b.target.id != channel_id:
            continue
        if k == "act" and b.target.id not in lin:
            continue
        if b.knowledge is None or b.knowledge.knows(entity_id):
            v.add(b.asset_id)
    logger.debug("visible assets entity=%s channel=%s lineage=%d → %d", entity_id, channel_id, len(lin), len(v))
    return frozenset(v)


@dataclass(frozen=True, kw_only=True)
class ResolvedSlot:
    slot: str
    asset_id: MediaAssetId
    binding_id: BindingId
    source_kind: str  # act | entity | channel | world
    source_id: str


@dataclass(frozen=True, kw_only=True)
class SlotView:
    cover: ResolvedSlot | None = None
    scene: ResolvedSlot | None = None
    bgm: ResolvedSlot | None = None
    ambience: ResolvedSlot | None = None

    def to_dict(self) -> dict[str, dict[str, str] | None]:
        out: dict[str, dict[str, str] | None] = {}
        for name in ("cover", "scene", "bgm", "ambience"):
            r: ResolvedSlot | None = getattr(self, name)
            out[name] = (
                {
                    "asset_id": r.asset_id,
                    "binding_id": r.binding_id,
                    "source_kind": r.source_kind,
                    "source_id": r.source_id,
                }
                if r
                else None
            )
        return out


def resolve_slot(
    slot: str,
    chain: Sequence[tuple[str, str] | None],
    bindings_by_target: Mapping[tuple[str, str], Sequence[MediaBinding]],
    *,
    as_entity: EntityId | None = None,
    author_view: bool = True,
) -> ResolvedSlot | None:
    """沿回退链（如 act → place 实体 → channel → world）取第一个可用绑定。

    ``author_view=False`` 时链上每一级先过 ``known(binding.knowledge, as_entity)``，不知道的跳过（而不是返回空）。
    """
    for link in chain:
        if link is None:
            continue
        for b in bindings_by_target.get(link, ()):
            if b.slot != slot:
                continue
            if not author_view and not b.visible_to(as_entity):
                logger.debug("slot %s skip binding=%s at %s:%s (not known by %s)", slot, b.id, *link, as_entity)
                continue
            return ResolvedSlot(slot=slot, asset_id=b.asset_id, binding_id=b.id, source_kind=link[0], source_id=link[1])
    return None


SLOT_CHAINS: Mapping[str, tuple[str, ...]] = {
    # 幕 > 地点 > 剧本 > 世界（不允许该槽位的层级自然取不到绑定）
    "cover": ("act", "place", "channel", "world"),
    "scene": ("act", "place", "channel", "world"),
    "bgm": ("act", "place", "channel", "world"),
    "ambience": ("act", "place", "channel", "world"),
}


def slot_chain(
    slot: str,
    *,
    world_id: WorldId,
    channel_id: ChannelId | None,
    act_id: ActId | None,
    place_entity_id: EntityId | None,
) -> list[tuple[str, str] | None]:
    ids = {"act": act_id, "place": place_entity_id, "channel": channel_id, "world": world_id}
    kinds = {"act": "act", "place": "entity", "channel": "channel", "world": "world"}
    return [(kinds[level], ids[level]) if ids[level] else None for level in SLOT_CHAINS[slot]]  # type: ignore[misc]


__all__ = ["SLOT_CHAINS", "ResolvedSlot", "SlotView", "resolve_slot", "slot_chain", "visible_asset_ids"]
