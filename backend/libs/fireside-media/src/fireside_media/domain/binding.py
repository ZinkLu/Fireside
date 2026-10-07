"""MediaBinding、Target、Slot 与槽位规则表（19-media.md §2.2）。"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, get_args, override  # Any：仅开放 JSON 载荷

from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import BindingId, EntityId, MediaAssetId, WorldId
from fireside_world.domain.model import Knowledge

logger = logging.getLogger(__name__)

TargetKind = Literal["world", "entity", "channel", "act", "fact"]
Slot = Literal["cover", "scene", "bgm", "ambience", "gallery", "illustration"]

TARGET_KINDS: frozenset[str] = frozenset(get_args(TargetKind))
SLOTS: frozenset[str] = frozenset(get_args(Slot))


@dataclass(frozen=True, kw_only=True)
class Target:
    kind: TargetKind
    id: str

    @override
    def __str__(self) -> str:
        return f"{self.kind}:{self.id}"

    @staticmethod
    def parse(value: str | Mapping[str, Any] | Target) -> Target:
        """接受 ``"act:act_…"``、``{"kind":…, "id":…}`` 或 Target。"""
        if isinstance(value, Target):
            return value
        if isinstance(value, Mapping):
            kind, id_ = value.get("kind"), value.get("id")
        else:
            kind, _, id_ = value.partition(":")
        if kind not in TARGET_KINDS or not id_:
            raise ValidationError("绑定目标格式不正确", {"target": str(value), "allowed": sorted(TARGET_KINDS)})
        return Target(kind=kind, id=str(id_))  # type: ignore[arg-type]

    def to_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "id": self.id}


@dataclass(frozen=True, kw_only=True)
class SlotRule:
    targets: frozenset[str]
    single: bool  # 单槽位：同一目标同一槽位至多一条（第二次绑定替换前者）
    entity_kinds: frozenset[str] | None = None  # 目标为 entity 时允许的实体类型；None = 不限
    default_scope: Literal["common", "secret"] | None = "common"  # fact 目标为 None（继承）


SLOT_RULES: Mapping[str, SlotRule] = {
    "cover": SlotRule(targets=frozenset({"world", "channel"}), single=True),
    "scene": SlotRule(targets=frozenset({"entity", "act"}), single=True, entity_kinds=frozenset({"place"})),
    "bgm": SlotRule(targets=frozenset({"channel", "act"}), single=True),
    "ambience": SlotRule(targets=frozenset({"entity", "act"}), single=True, entity_kinds=frozenset({"place"})),
    "gallery": SlotRule(targets=frozenset({"world", "entity", "channel", "act"}), single=False),
    "illustration": SlotRule(targets=frozenset({"fact"}), single=False, default_scope=None),
}

# 槽位适合的素材类型
SLOT_MEDIA_KIND: Mapping[str, str | None] = {
    "cover": "image",
    "scene": "image",
    "bgm": "audio",
    "ambience": "audio",
    "gallery": None,
    "illustration": "image",
}


@dataclass(frozen=True, kw_only=True)
class MediaBinding:
    id: BindingId
    world_id: WorldId
    asset_id: MediaAssetId
    target: Target
    slot: Slot
    knowledge: Knowledge | None = None  # fact 目标为空（继承 fact 的 knowledge）
    sort_order: int = 0
    created_at: datetime
    updated_at: datetime

    def visible_to(self, entity_id: EntityId | None) -> bool:
        """非 fact 绑定的 ``known()``；fact 绑定的可见性由 facts_known 决定，不在此处判断。"""
        if self.knowledge is None:
            return True
        return self.knowledge.knows(entity_id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "world_id": self.world_id,
            "asset_id": self.asset_id,
            "target": self.target.to_dict(),
            "slot": self.slot,
            "knowledge": (
                {"scope": self.knowledge.scope, "known_by": list(self.knowledge.known_by)} if self.knowledge else None
            ),
            "sort_order": self.sort_order,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def check_slot(target: Target, slot: str, *, entity_kind: str | None = None, media_kind: str | None = None) -> SlotRule:
    """组合校验（§2.2 表）。非法 → ``E_VALIDATION``。"""
    rule = SLOT_RULES.get(slot)
    if rule is None:
        raise ValidationError("槽位不正确", {"slot": slot, "allowed": sorted(SLOTS)})
    if target.kind not in rule.targets:
        raise ValidationError(
            "这个槽位不能挂在这类目标上", {"slot": slot, "target_kind": target.kind, "allowed": sorted(rule.targets)}
        )
    if target.kind == "entity" and rule.entity_kinds is not None and entity_kind not in rule.entity_kinds:
        raise ValidationError(
            "这个槽位只能挂在地点上", {"slot": slot, "entity_kind": entity_kind, "allowed": sorted(rule.entity_kinds)}
        )
    want = SLOT_MEDIA_KIND.get(slot)
    if want is not None and media_kind is not None and media_kind != want:
        raise ValidationError("素材类型与槽位不符", {"slot": slot, "kind": media_kind, "expected": want})
    return rule


def default_knowledge(slot: str) -> Knowledge | None:
    rule = SLOT_RULES[slot]
    if rule.default_scope is None:
        return None
    return Knowledge(scope=rule.default_scope)


def knowledge_from(value: Knowledge | Mapping[str, Any] | None) -> Knowledge | None:
    if value is None or isinstance(value, Knowledge):
        return value
    scope = value.get("scope", "common")
    if scope not in ("common", "secret"):
        raise ValidationError("知晓范围不正确", {"scope": scope})
    return Knowledge(scope=scope, known_by=tuple(value.get("known_by") or ()))


__all__ = [
    "SLOTS",
    "SLOT_MEDIA_KIND",
    "SLOT_RULES",
    "TARGET_KINDS",
    "MediaBinding",
    "Slot",
    "SlotRule",
    "Target",
    "TargetKind",
    "check_slot",
    "default_knowledge",
    "knowledge_from",
]
