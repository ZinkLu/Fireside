"""组合用例（15-server.md §4.2）：跨同层领域包、无天然归属者的编排。只调用各包应用服务。"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from fireside_channel.application import channels as ch
from fireside_channel.domain.model import ChannelSettings, Occupant
from fireside_channel.domain.permissions.matrix import PermissionMatrix
from fireside_rehearsal.application import acts as acts_uc
from fireside_rehearsal.application.cast import UowEntityProbe
from fireside_timeline.application import service as tl
from fireside_timeline.domain.model import Scene

logger = logging.getLogger(__name__)


class UowParallelLimit:
    """``channel.settings.parallel_limit ?? policy.parallel_limit``。"""

    def __init__(self, uow: Any, default: int) -> None:
        self.uow, self.default = uow, default

    def limit_for(self, channel_id: str) -> int:
        c = self.uow.channels.get(channel_id)
        if c is not None and c.settings.parallel_limit:
            return c.settings.parallel_limit
        return self.default


def create_channel_with_timeline(
    uow: Any,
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
    if uow.worlds.get(world_id) is None:
        from fireside_kernel.errors import NotFound

        raise NotFound("world", world_id)
    c = ch.create_channel(
        uow,
        UowEntityProbe(uow),
        world_id=world_id,
        title=title,
        preset=preset,
        matrix=matrix,
        seats=seats,
        settings=settings,
        owner_principal_id=owner_principal_id,
    )
    tl.ensure_timeline(uow, c.id)
    logger.info("channel with timeline created channel=%s", c.id)
    return c


def open_act_with_reminders(
    uow: Any,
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
    act, rec = acts_uc.open_act(
        uow,
        branch_id=branch_id,
        direction=direction,
        present_seat_ids=present_seat_ids,
        title=title,
        scene=scene,
        is_key_act=is_key_act,
        force=force,
        policy=UowParallelLimit(uow, parallel_default),
    )
    reminders = pre_act_reminders_safe(uow, act.id)
    return act, rec, reminders


def pre_act_reminders_safe(uow: Any, act_id: str) -> list[Any]:
    try:
        import fireside_insight as ins

        return list(ins.pre_act_reminders(uow, act_id))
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
def install_sample(c: Any, name: str, *, fresh: bool = False) -> tuple[dict[str, Any], bool]:
    """幂等：已安装且世界仍在 → 返回既有 id（created=False）；``fresh`` → 另装一份。"""
    import json

    import fireside_samples as samples
    from fireside_export.schema import ExchangeSchemaValidator
    from fireside_import import load_module

    with c.uow(readonly=True) as u:
        existing = u.sample_installs.find(name)
    if existing and not fresh:
        logger.info("sample %s already installed world=%s", name, existing["world_id"])
        return {k: existing[k] for k in ("world_id", "channel_id", "branch_id", "act_id")}, False
    bundle = samples.load(name)
    data = json.dumps(bundle.exchange, ensure_ascii=False).encode("utf-8")
    with c.uow() as u:
        res = load_module(u, data, schema=ExchangeSchemaValidator(), filename=f"{name}.json", restorer=c.restorer)
        world_id = res.world_id
        u.execute("UPDATE worlds SET origin_kind='sample' WHERE id=?", (world_id,))
        if fresh and existing:
            n = len([1 for _ in u.execute("SELECT 1 FROM sample_installs WHERE name=?", (name,)).fetchall()])
            u.execute("UPDATE worlds SET name = name || ? WHERE id=?", (f"（{n + 1}）", world_id))
        names = {e["id"]: e["name"] for e in bundle.exchange.get("entities", [])}
        by_name = {e.name: e.id for e in u.entities.list(world_id)}

        def ref(r: str) -> str:
            return by_name[names[r]]

        fa = bundle.first_act
        chd = fa["channel"]
        seats = [
            ch.SeatSpec(entity_id=ref(s["entity_ref"]), occupant=default_occupant(s.get("occupant", "agent"), None))
            for s in chd.get("seats", [])
        ]
        from fireside_store.codec import from_jsonable

        settings = from_jsonable(ChannelSettings, chd["settings"]) if chd.get("settings") else None
        owner = _owner_id(u)
        channel = create_channel_with_timeline(
            u,
            world_id=world_id,
            title=chd["title"],
            preset=chd.get("preset", "screenwriter"),
            matrix=None,
            seats=seats,
            settings=settings,
            owner_principal_id=owner,
        )
        t = tl.get_timeline(u, channel.id)
        seat_by_entity = {s.entity_id: s.id for s in u.seats.by_channel(channel.id) if s.entity_id}
        act_d = fa["act"]
        d = act_d["direction"]
        from fireside_rehearsal.domain.model import Placeholder

        direction = acts_uc.DirectionInput(
            text=d["text"],
            granularity=d.get("granularity", "intent"),
            axis=d.get("axis"),
            placeholders=tuple(
                Placeholder(function=p["function"], target=ref(p["target"]) if p.get("target") else None)
                for p in d.get("placeholders", [])
            ),
        )
        scene = Scene(**act_d["scene"]) if act_d.get("scene") else None
        act, _rec, _rem = open_act_with_reminders(
            u,
            branch_id=t.canon_branch_id,
            direction=direction,
            present_seat_ids=[seat_by_entity[ref(r)] for r in act_d.get("present", [])],
            title=act_d.get("title"),
            scene=scene,
            is_key_act=bool(act_d.get("is_key_act")),
            force=True,
            parallel_default=c.config.policy.parallel_limit,
        )
        u.sample_installs.add(
            name=name,
            version=bundle.manifest.version,
            world_id=world_id,
            channel_id=channel.id,
            branch_id=t.canon_branch_id,
            act_id=act.id,
        )
        u.commit()
    out = {"world_id": world_id, "channel_id": channel.id, "branch_id": t.canon_branch_id, "act_id": act.id}
    logger.info("sample %s installed %s", name, out)
    return out, True


def _owner_id(u: Any) -> str | None:
    try:
        import fireside_access as acc

        return acc.ensure_owner(u).id
    except Exception:  # noqa: BLE001
        return None
