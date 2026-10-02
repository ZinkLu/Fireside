"""组合用例（15-server.md §4.2）：跨同层领域包、无天然归属者的编排。只调用各包应用服务。"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from fireside_channel.application import channels as ch
from fireside_channel.domain.model import ChannelSettings, Occupant
from fireside_channel.domain.permissions.matrix import PermissionMatrix
from fireside_rehearsal.application import acts as acts_uc
from fireside_rehearsal.application.cast import RepoEntityProbe
from fireside_rehearsal.domain.model import Placeholder
from fireside_store import transaction_scope
from fireside_timeline.application import service as tl
from fireside_timeline.domain.model import Scene
from fireside_world.domain.model import Origin
from pydantic import TypeAdapter

logger = logging.getLogger(__name__)


class RepoParallelLimit:
    """``channel.settings.parallel_limit ?? policy.parallel_limit``。"""

    def __init__(self, repos: Any, default: int) -> None:
        self.repos, self.default = repos, default

    async def limit_for(self, channel_id: str) -> int:
        c = await self.repos.channels.get(channel_id)
        if c is not None and c.settings.parallel_limit:
            return c.settings.parallel_limit
        return self.default


async def create_channel_with_timeline(
    repos: Any,
    *,
    world_id: str,
    title: str,
    preset: str | None,
    matrix: PermissionMatrix | None,
    seats: Sequence[ch.SeatSpec],
    settings: ChannelSettings | None,
    owner_principal_id: str | None,
    trpg_enabled: bool = True,
) -> Any:
    """一个 UoW：建剧本（驱动席 + 席位 + 矩阵）→ 建版本线（首条分支 = 正传）。"""
    from fireside_kernel.errors import ErrorCode, PreconditionFailed

    if not trpg_enabled and (preset == "trpg" or (matrix is not None and matrix.adjudication)):
        raise PreconditionFailed(ErrorCode.E_PERMISSION_MATRIX, "跑团写法尚未在本安装开放")
    if await repos.worlds.get(world_id) is None:
        from fireside_kernel.errors import NotFound

        raise NotFound("world", world_id)
    c = await ch.create_channel(
        repos,
        RepoEntityProbe(repos),
        world_id=world_id,
        title=title,
        preset=preset,
        matrix=matrix,
        seats=seats,
        settings=settings,
        owner_principal_id=owner_principal_id,
    )
    await tl.ensure_timeline(repos, c.id)
    logger.info("channel with timeline created channel=%s", c.id)
    return c


async def open_act_with_reminders(
    repos: Any,
    *,
    branch_id: str,
    direction: acts_uc.DirectionInput,
    present_seat_ids: Sequence[str],
    title: str | None,
    scene: Scene | None,
    is_key_act: bool,
    force: bool,
    parallel_default: int,
) -> tuple[Any, Any, list[Any]]:
    act, rec = await acts_uc.open_act(
        repos,
        branch_id=branch_id,
        direction=direction,
        present_seat_ids=present_seat_ids,
        title=title,
        scene=scene,
        is_key_act=is_key_act,
        force=force,
        policy=RepoParallelLimit(repos, parallel_default),
    )
    reminders = await pre_act_reminders_safe(repos, act.id)
    return act, rec, reminders


async def pre_act_reminders_safe(repos: Any, act_id: str) -> list[Any]:
    try:
        import fireside_insight as ins

        return list(await ins.pre_act_reminders(repos, act_id))
    except Exception:  # noqa: BLE001 - 提醒失败只记日志，不阻塞开幕
        logger.warning("pre-act reminders failed for act %s", act_id, exc_info=True)
        return []


def default_occupant(kind: str, principal_id: str | None) -> Occupant:
    if kind == "human":
        return Occupant(kind="human", principal_id=principal_id)
    if kind == "vacant":
        return Occupant(kind="vacant")
    return Occupant(kind="agent")


# ------------------------------------------------------------------ 示例世界（16-cli-and-samples.md §4.6）
@dataclass(frozen=True, kw_only=True)
class InstalledSample:
    world_id: str
    channel_id: str
    branch_id: str
    act_id: str


async def install_sample(c: Any, name: str, *, fresh: bool = False) -> tuple[InstalledSample, bool]:
    """幂等：已安装且世界仍在 → 返回既有 id（created=False）；``fresh`` → 另装一份。

    整个安装是一个写事务（导入模组 → 建剧本与版本线 → 开首幕 → 记安装）。
    """
    import fireside_samples as samples
    from fireside_export.schema import ExchangeSchemaValidator
    from fireside_import import load_module

    repos = c.repos
    existing = await repos.sample_installs.find(name)
    if existing is not None and not fresh:
        logger.info("sample %s already installed world=%s", name, existing.world_id)
        return (
            InstalledSample(
                world_id=existing.world_id,
                channel_id=existing.channel_id,
                branch_id=existing.branch_id,
                act_id=existing.act_id,
            ),
            False,
        )
    bundle = await samples.load(name)
    data = json.dumps(bundle.exchange, ensure_ascii=False).encode("utf-8")
    async with transaction_scope():
        res = await load_module(
            repos, data, schema=ExchangeSchemaValidator(), filename=f"{name}.json", restorer=c.restorer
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

        def ref(r: str) -> str:
            return by_name[names[r]]

        fa = bundle.first_act
        seats = [
            ch.SeatSpec(entity_id=ref(s.entity_ref), occupant=default_occupant(s.occupant, None))
            for s in fa.channel.seats
        ]
        settings = TypeAdapter(ChannelSettings).validate_python(fa.channel.settings) if fa.channel.settings else None
        channel = await create_channel_with_timeline(
            repos,
            world_id=world_id,
            title=fa.channel.title,
            preset=fa.channel.preset,
            matrix=None,
            seats=seats,
            settings=settings,
            owner_principal_id=await _owner_id(repos),
        )
        t = await tl.get_timeline(repos, channel.id)
        if t.canon_branch_id is None:
            raise RuntimeError("new channel has no canon branch")
        seat_by_entity = {s.entity_id: s.id for s in await repos.seats.by_channel(channel.id) if s.entity_id}
        d = fa.act.direction
        direction = acts_uc.DirectionInput(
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
        act, _rec, _rem = await open_act_with_reminders(
            repos,
            branch_id=t.canon_branch_id,
            direction=direction,
            present_seat_ids=[seat_by_entity[ref(r)] for r in fa.act.present],
            title=fa.act.title,
            scene=scene,
            is_key_act=fa.act.is_key_act,
            force=True,
            parallel_default=c.config.policy.parallel_limit,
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


async def _owner_id(repos: Any) -> str | None:
    try:
        import fireside_access as acc

        return (await acc.ensure_owner(repos)).id
    except Exception:  # noqa: BLE001
        logger.debug("owner principal unavailable", exc_info=True)
        return None
