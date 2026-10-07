"""组合用例（15-server.md §4.2）：跨同层领域包、无天然归属者的编排。只调用各包应用服务。"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from fireside_channel.application import SeatSpec
from fireside_channel.domain.model import Channel, ChannelSettings, Occupant
from fireside_channel.domain.permissions.matrix import PermissionMatrix
from fireside_channel.domain.ports import ChannelRepository
from fireside_insight.domain.reminder import Reminder
from fireside_ioc import BaseService
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed
from fireside_kernel.ids import ActId, BranchId, ChannelId, EntityId, PrincipalId, SeatId, ThemeTemplateId, WorldId
from fireside_rehearsal.application.acts import DirectionInput
from fireside_rehearsal.domain.model import ActRecord, Placeholder
from fireside_store import SqlRepositories, transaction_scope
from fireside_timeline.domain.model import Act, Scene
from fireside_world.domain.model import Origin
from pydantic import TypeAdapter

from fireside_server.config import FiresideConfig

if TYPE_CHECKING:
    from fireside_access.application import ViewResolverService
    from fireside_channel.application import ChannelService
    from fireside_import.application import ModuleLoaderService
    from fireside_insight.application import ReminderService
    from fireside_media.application import MediaRestoreService
    from fireside_rehearsal.application import ActService, RepoEntityProbe
    from fireside_theme.application import ThemeService
    from fireside_timeline.application import TimelineService

logger = logging.getLogger(__name__)


class RepoParallelLimit:
    """``channel.settings.parallel_limit ?? policy.parallel_limit``（每次开幕带着当次的缺省值构造）。"""

    def __init__(self, channels: ChannelRepository, default: int) -> None:
        self.channels, self.default = channels, default

    async def limit_for(self, channel_id: ChannelId) -> int:
        c = await self.channels.get(channel_id)
        if c is not None and c.settings.parallel_limit:
            return c.settings.parallel_limit
        return self.default


def default_occupant(kind: str, principal_id: PrincipalId | None) -> Occupant:
    if kind == "human":
        return Occupant(kind="human", principal_id=principal_id)
    if kind == "vacant":
        return Occupant(kind="vacant")
    return Occupant(kind="agent")


# ------------------------------------------------------------------ 示例世界（16-cli-and-samples.md §4.6）
@dataclass(frozen=True, kw_only=True)
class InstalledSample:
    world_id: WorldId
    channel_id: ChannelId
    branch_id: BranchId
    act_id: ActId


class CompositionService(BaseService):
    """跨同层领域包、无天然归属者的编排（建剧本 + 版本线、开幕 + 提醒、装示例世界）。"""

    repos: SqlRepositories
    config: FiresideConfig
    channel_service: ChannelService
    timeline_service: TimelineService
    theme_service: ThemeService
    act_service: ActService
    reminder_service: ReminderService
    view_resolver_service: ViewResolverService
    module_loader_service: ModuleLoaderService
    media_restore_service: MediaRestoreService
    entity_probe: RepoEntityProbe

    async def create_channel_with_timeline(
        self,
        *,
        world_id: WorldId,
        title: str,
        preset: str | None,
        matrix: PermissionMatrix | None,
        seats: Sequence[SeatSpec],
        settings: ChannelSettings | None,
        owner_principal_id: PrincipalId | None,
        trpg_enabled: bool = True,
        theme_template_id: ThemeTemplateId | None = None,
    ) -> Channel:
        """一个 UoW：建剧本（驱动席 + 席位 + 矩阵）→ 建版本线（首条分支 = 正传）。"""
        if not trpg_enabled and (preset == "trpg" or (matrix is not None and matrix.adjudication)):
            raise PreconditionFailed(ErrorCode.E_PERMISSION_MATRIX, "跑团写法尚未在本安装开放")
        if await self.repos.worlds.get(world_id) is None:
            raise NotFound("world", world_id)
        c = await self.channel_service.create_channel(
            self.entity_probe,
            world_id=world_id,
            title=title,
            preset=preset,
            matrix=matrix,
            seats=seats,
            settings=settings,
            owner_principal_id=owner_principal_id,
        )
        await self.timeline_service.ensure_timeline(c.id)
        theme = await self.theme_service.ensure(c.id)
        if theme_template_id is not None:
            await self.theme_service.apply(c.id, template_id=theme_template_id, expected_revision=theme.revision)
        logger.info("channel with timeline created channel=%s", c.id)
        return c

    async def open_act_with_reminders(
        self,
        *,
        branch_id: BranchId,
        direction: DirectionInput,
        present_seat_ids: Sequence[SeatId],
        title: str | None,
        scene: Scene | None,
        is_key_act: bool,
        force: bool,
        parallel_default: int,
    ) -> tuple[Act, ActRecord, list[Reminder]]:
        act, rec = await self.act_service.open_act(
            branch_id=branch_id,
            direction=direction,
            present_seat_ids=present_seat_ids,
            title=title,
            scene=scene,
            is_key_act=is_key_act,
            force=force,
            policy=RepoParallelLimit(self.repos.channels, parallel_default),
        )
        reminders = await self.pre_act_reminders_safe(act.id)
        return act, rec, reminders

    async def pre_act_reminders_safe(self, act_id: ActId) -> list[Reminder]:
        try:
            return list(await self.reminder_service.pre_act_reminders(act_id, config=self.config.insight))
        except Exception:  # noqa: BLE001 - 提醒失败只记日志，不阻塞开幕
            logger.warning("pre-act reminders failed for act %s", act_id, exc_info=True)
            return []

    async def install_sample(self, name: str, *, fresh: bool = False) -> tuple[InstalledSample, bool]:
        """幂等：已安装且世界仍在 → 返回既有 id（created=False）；``fresh`` → 另装一份。

        整个安装是一个写事务（导入模组 → 建剧本与版本线 → 开首幕 → 记安装）。
        """
        import fireside_samples as samples

        repos = self.repos
        existing = await repos.sample_installs.find(name)
        if existing is not None and not fresh:
            channel_id, branch_id, act_id = existing.channel_id, existing.branch_id, existing.act_id
            if channel_id is not None and branch_id is not None and act_id is not None:
                logger.info("sample %s already installed world=%s", name, existing.world_id)
                return (
                    InstalledSample(
                        world_id=existing.world_id, channel_id=channel_id, branch_id=branch_id, act_id=act_id
                    ),
                    False,
                )
            logger.warning("sample %s install record is incomplete; reinstalling", name)
        bundle = await samples.load(name)
        data = json.dumps(bundle.exchange, ensure_ascii=False).encode("utf-8")
        async with transaction_scope():
            res = await self.module_loader_service.load_module(
                data, filename=f"{name}.json", restorer=self.media_restore_service.restore_imported_asset
            )
            world_id = res.world_id
            world = await repos.worlds.get(world_id)
            if world is not None:
                new_name = world.name
                if fresh and existing is not None:
                    new_name = f"{world.name}（{await repos.sample_installs.count(name) + 1}）"
                await repos.worlds.save(replace(world, origin=Origin(kind="sample"), name=new_name))
            names = {str(e["id"]): str(e["name"]) for e in bundle.exchange.get("entities", [])}
            by_name = {e.name: e.id for e in await repos.entities.list(world_id)}

            def ref(r: str) -> EntityId:
                return by_name[names[r]]

            fa = bundle.first_act
            seats = [
                SeatSpec(entity_id=ref(s.entity_ref), occupant=default_occupant(s.occupant, None))
                for s in fa.channel.seats
            ]
            settings = (
                TypeAdapter(ChannelSettings).validate_python(fa.channel.settings) if fa.channel.settings else None
            )
            channel = await self.create_channel_with_timeline(
                world_id=world_id,
                title=fa.channel.title,
                preset=fa.channel.preset,
                matrix=None,
                seats=seats,
                settings=settings,
                owner_principal_id=await self._owner_id(),
            )
            t = await self.timeline_service.get_timeline(channel.id)
            if t.canon_branch_id is None:
                raise RuntimeError("new channel has no canon branch")
            seat_by_entity = {s.entity_id: s.id for s in await repos.seats.by_channel(channel.id) if s.entity_id}
            d = fa.act.direction
            direction = DirectionInput(
                text=d.text,
                granularity=d.granularity,  # type: ignore[arg-type]
                axis=d.axis,
                placeholders=tuple(
                    Placeholder(function=p.function, target=ref(p.target) if p.target else None) for p in d.placeholders
                ),
            )
            scene = (
                Scene(time=fa.act.scene.time, place=fa.act.scene.place, setting=fa.act.scene.setting)
                if fa.act.scene
                else None
            )
            act, _rec, _rem = await self.open_act_with_reminders(
                branch_id=t.canon_branch_id,
                direction=direction,
                present_seat_ids=[seat_by_entity[ref(r)] for r in fa.act.present],
                title=fa.act.title,
                scene=scene,
                is_key_act=fa.act.is_key_act,
                force=True,
                parallel_default=self.config.policy.parallel_limit,
            )
            await repos.sample_installs.add(
                name=name,
                version=bundle.manifest.version,
                world_id=world_id,
                channel_id=channel.id,
                branch_id=t.canon_branch_id,
                act_id=act.id,
            )
        out = InstalledSample(world_id=world_id, channel_id=channel.id, branch_id=t.canon_branch_id, act_id=act.id)
        logger.info("sample %s installed %s", name, out)
        return out, True

    async def _owner_id(self) -> PrincipalId | None:
        try:
            return (await self.view_resolver_service.ensure_owner()).id
        except Exception:  # noqa: BLE001
            logger.debug("owner principal unavailable", exc_info=True)
            return None
