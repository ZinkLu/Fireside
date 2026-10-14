"""作者的剧本读取：范围锁定会话世界，分支按血统读取，与作者界面相同。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fireside_channel.domain.model import Event, Seat
from fireside_channel.domain.ports import ChannelRepository, EventRepository, SeatRepository
from fireside_ioc import BaseService
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.ids import BranchId, ChannelId, WorldId
from fireside_timeline.domain.model import Act, Branch
from fireside_timeline.domain.ports import ActRepository, BranchRepository
from fireside_world.domain.model import Fact
from pydantic import TypeAdapter

from fireside_authoring.domain.model import Citation

if TYPE_CHECKING:
    from fireside_world.application import WorldQueryService

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class StoryContents:
    title: str
    branch: Branch
    acts: tuple[Act, ...]
    seats: tuple[Seat, ...]
    events: tuple[Event, ...]
    facts: tuple[Fact, ...]


class AuthoringReadService(BaseService):
    channels: ChannelRepository
    branches: BranchRepository
    acts: ActRepository
    events: EventRepository
    seats: SeatRepository
    world_queries: WorldQueryService

    async def stories(self, world_id: WorldId) -> str:
        rows: list[str] = []
        for channel in await self.channels.list(world_id=world_id, include_archived=True):
            rows.append(f"[{channel.id}] {channel.title} ({channel.status})")
            for branch in await self.branches.by_channel(channel.id):
                rows.append(f"  [{branch.id}] {branch.name} ({branch.status})")
        logger.debug("authoring story index world=%s rows=%d", world_id, len(rows))
        return "\n".join(rows) or "当前世界暂无剧本。"

    async def story(self, world_id: WorldId, channel_id: str, branch_id: str) -> Citation:
        channel = await self.channels.get(ChannelId(channel_id))
        if channel is None or channel.world_id != world_id:
            raise NotFound("当前世界的剧本", channel_id)
        branch = await self.branches.get(BranchId(branch_id))
        if branch is None or branch.channel_id != channel.id:
            raise ValidationError("分支不属于所选剧本")
        tip = branch.draft_act_id or branch.tip_act_id
        acts = tuple(await self.acts.lineage(tip)) if tip else ()
        lineage = [act.id for act in acts]
        events = await self.events.by_acts(lineage)
        facts = await self.world_queries.effective_on_lineage(world_id, channel.id, lineage)
        # JSON 作为工具正文；领域对象先转成各自已声明的结构，不接受模型传入的任意查询。
        content = StoryContents(
            title=channel.title,
            branch=branch,
            acts=acts,
            seats=tuple(await self.seats.by_channel(channel.id)),
            events=tuple(events),
            facts=tuple(facts),
        )
        logger.debug(
            "authoring read story world=%s channel=%s branch=%s events=%d", world_id, channel_id, branch_id, len(events)
        )
        return Citation(
            kind="story",
            id=branch.id,
            label=f"{channel.title} · {branch.name}",
            excerpt=TypeAdapter(StoryContents).dump_json(content).decode(),
            url=f"/channels/{channel.id}?branch={branch.id}",
        )
