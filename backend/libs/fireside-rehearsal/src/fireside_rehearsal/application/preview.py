"""试调用（20-agents.md §6，AC-AGT-07）：让某个席位的 actor 实例在一幕上跑一回合，**不落事件**，只写 trace。

与 ``RunExecutor._agent_turn`` 的读半边完全相同（同一个 hydrate、同一个镜头），所以试出来的就是推演时会发生的。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fireside_agents import AgentHost, AgentTrace
from fireside_agents.contracts import TurnHints
from fireside_agents.outputs import TurnOutput
from fireside_kernel.errors import NotFound, ValidationError
from fireside_llm import CallContext

from fireside_rehearsal.application.acts import ensure_record
from fireside_rehearsal.application.digest import entity_index, seat_infos
from fireside_rehearsal.application.lenses import UowSeatLens
from fireside_rehearsal.config import RehearsalConfig

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class TurnPreview:
    seat_id: str
    act_id: str
    output: TurnOutput
    inner_monologues: tuple[str, ...]
    trace: AgentTrace
    context_tokens: int


def preview_turn(
    *,
    uow_factory: Callable[..., Any],
    hydration: Any,
    gateway: Any,
    host: AgentHost,
    seat_id: str,
    act_id: str,
    config: RehearsalConfig | None = None,
) -> TurnPreview:
    cfg = config or RehearsalConfig()
    with uow_factory(readonly=True) as u:
        seat = u.seats.get(seat_id)
        if seat is None:
            raise NotFound("seat", seat_id)
        if seat.role != "character":
            raise ValidationError("驱动席没有角色实例", {"seat_id": seat_id})
        act = u.acts.get(act_id)
        if act is None or act.channel_id != seat.channel_id:
            raise NotFound("act", act_id)
        channel = u.channels.get(seat.channel_id)
        infos = {i.seat_id: i for i in seat_infos(u, channel.id)}
        rec = u.act_records.get(act_id) if act.status == "committed" else None
        present_ids = list(rec.present_seat_ids) if rec else None
    if present_ids is None:
        with uow_factory() as u:  # 草稿幕可能还没有 ActRecord：补一个缺省的（与开推演时相同）
            present_ids = list(ensure_record(u, act_id).present_seat_ids)
            u.commit()
    ctx = CallContext(
        world_id=channel.world_id,
        channel_id=channel.id,
        act_id=act_id,
        seat_id=seat_id,
        tier_overrides=dict(channel.settings.tier_overrides or {}) or None,
    )
    spec = gateway.resolve_model("actor_turn", ctx)
    from fireside_memory import Budget

    budget = Budget(
        model_id=spec.id,
        context_window=spec.context_window,
        reserve_for_output=min(cfg.reserve_for_output, max(256, spec.context_window // 4)),
    )
    with uow_factory(readonly=True) as u:
        upto = u.events.max_seq(act_id)
        hctx = hydration.hydrate(u, seat_id, act_id, upto, budget, ctx)
        ents = entity_index(u, channel.world_id)
    present = [infos[s] for s in present_ids if s in infos]
    info = infos[seat_id]
    lens = UowSeatLens(
        uow_factory,
        seat_id=seat_id,
        entity_id=info.entity_id or "",
        name=info.name,
        channel_id=channel.id,
        world_id=channel.world_id,
        act_id=act_id,
        upto_seq=upto,
        surroundings=f"公开场合；在场：{'、'.join(p.name for p in present) or '只有你'}",
    )
    m = channel.permissions
    hints = TurnHints(
        persona_kind=seat.occupant.persona_kind or m.agent_persona_kind,
        player_persona=(seat.occupant.player_persona.__dict__ if seat.occupant.player_persona else None),
        allow_check=m.adjudication,
        allow_private_request=m.private_channel,
        present=present,
        entity_index=ents,
        lens=lens,
        dry_run=True,
    )
    res = host.actor(channel.id, seat_id).take_turn(hctx.as_text(), info, hints, ctx)
    logger.info(
        "preview turn seat=%s act=%s monologues=%d tools=%s",
        seat_id,
        act_id,
        len(res.inner_monologues),
        [c.name for c in res.trace.tool_calls],
    )
    return TurnPreview(
        seat_id=seat_id,
        act_id=act_id,
        output=res.output,
        inner_monologues=res.inner_monologues,
        trace=res.trace,
        context_tokens=hctx.meta.tokens_total,
    )


__all__ = ["TurnPreview", "preview_turn"]
