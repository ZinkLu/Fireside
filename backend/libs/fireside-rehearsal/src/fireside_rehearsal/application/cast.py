"""``ActCastProvider`` 的实现（D-038：channel 声明、rehearsal 实现）与 world 侧 ``EntityProbe``。"""

from __future__ import annotations

import logging
from typing import Any

from fireside_channel.domain.model import ActCast
from fireside_kernel.errors import NotFound

logger = logging.getLogger(__name__)


class UowCastProvider:
    """本幕在场席位来自 ``ActRecord.present_seat_ids``；草稿状态与场次地点来自 timeline.Act。"""

    def __init__(self, uow: Any) -> None:
        self.uow = uow

    def cast(self, act_id: str) -> ActCast:
        act = self.uow.acts.get(act_id)
        if act is None:
            raise NotFound("act", act_id)
        present = self.uow.act_records.present_seat_ids(act_id)
        if present is None and act.parent_act_id:
            # 整理草稿的 ActRecord 可能还没建：沿用父幕在场
            present = self.uow.act_records.present_seat_ids(act.parent_act_id) or []
        place = act.scene.place if act.scene else None
        return ActCast(
            present_seat_ids=frozenset(present or ()),
            is_draft=act.status == "draft",
            scene_place=place,
            channel_id=act.channel_id,
        )


class UowEntityProbe:
    def __init__(self, uow: Any) -> None:
        self.uow = uow

    def is_active_character(self, world_id: str, entity_id: str) -> bool:
        e = self.uow.entities.get(entity_id)
        return bool(e and e.world_id == world_id and e.kind == "character" and e.status == "active")

    def display_name(self, entity_id: str | None) -> str:
        if not entity_id:
            return "驱动席"
        e = self.uow.entities.get(entity_id)
        return e.name if e else "某人"

    def sheet(self, entity_id: str) -> dict[str, Any]:
        e = self.uow.entities.get(entity_id)
        return dict(e.profile.sheet or {}) if e and e.profile else {}
