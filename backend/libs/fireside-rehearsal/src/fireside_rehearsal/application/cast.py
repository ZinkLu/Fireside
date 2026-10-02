"""``ActCastProvider`` 的实现（D-038：channel 声明、rehearsal 实现）与 world 侧 ``EntityProbe``。

两者都只包一层 ``repos``（进程级单例），可以随用随建，也可以长期持有。
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any, Protocol

from fireside_channel.domain.model import ActCast
from fireside_kernel.errors import NotFound
from fireside_timeline.domain.ports import ActRepository
from fireside_world.domain.ports import EntityRepository

logger = logging.getLogger(__name__)


class _PresentSeats(Protocol):
    async def present_seat_ids(self, act_id: str) -> list[str] | None: ...


class CastRepos(Protocol):
    @property
    def acts(self) -> ActRepository: ...
    @property
    def act_records(self) -> _PresentSeats: ...


class ProbeRepos(Protocol):
    @property
    def entities(self) -> EntityRepository: ...


class RepoCastProvider:
    """本幕在场席位来自 ``ActRecord.present_seat_ids``；草稿状态与场次地点来自 timeline.Act。"""

    def __init__(self, repos: CastRepos) -> None:
        self.repos = repos

    async def cast(self, act_id: str) -> ActCast:
        act = await self.repos.acts.get(act_id)
        if act is None:
            raise NotFound("act", act_id)
        present = await self.repos.act_records.present_seat_ids(act_id)
        if present is None and act.parent_act_id:
            # 整理草稿的 ActRecord 可能还没建：沿用父幕在场
            present = await self.repos.act_records.present_seat_ids(act.parent_act_id) or []
        place = act.scene.place if act.scene else None
        return ActCast(
            present_seat_ids=frozenset(present or ()),
            is_draft=act.status == "draft",
            scene_place=place,
            channel_id=act.channel_id,
        )


class RepoEntityProbe:
    def __init__(self, repos: ProbeRepos) -> None:
        self.repos = repos

    async def is_active_character(self, world_id: str, entity_id: str) -> bool:
        e = await self.repos.entities.get(entity_id)
        return bool(e and e.world_id == world_id and e.kind == "character" and e.status == "active")

    async def display_name(self, entity_id: str | None) -> str:
        if not entity_id:
            return "驱动席"
        e = await self.repos.entities.get(entity_id)
        return e.name if e else "某人"

    async def sheet(self, entity_id: str) -> Mapping[str, Any]:
        """规则书角色卡（开放结构，形状由规则引擎决定）。"""
        e = await self.repos.entities.get(entity_id)
        return dict(e.profile.sheet or {}) if e and e.profile else {}


__all__ = ["CastRepos", "ProbeRepos", "RepoCastProvider", "RepoEntityProbe"]
