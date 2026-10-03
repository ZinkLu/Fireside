"""StateDigest：驱动席侧的全知摘要（07-rehearsal.md §2.6）。作者视图，零模型调用。"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any

from fireside_channel.application.queries import author_view_events, visible_events
from fireside_kernel.text import act_no_zh
from fireside_world.application.queries import effective_on_lineage, facts_known_on_lineage

from fireside_rehearsal.domain.ports import SeatInfo, StateDigest

logger = logging.getLogger(__name__)

#: 只属于某个角色心里的事件种类；作者侧的摘要、总结输入都不含它们。
INNER_KINDS: frozenset[str] = frozenset({"inner_monologue"})


async def seat_infos(
    repos: Any, channel_id: str, seat_ids: list[str] | tuple[str, ...] | None = None
) -> list[SeatInfo]:
    seats = await repos.seats.by_channel(channel_id)
    ents = {e.id: e for e in await repos.entities.by_ids([s.entity_id for s in seats if s.entity_id])}
    out = []
    for s in seats:
        if s.role != "character" or (seat_ids is not None and s.id not in seat_ids):
            continue
        e = ents.get(s.entity_id)
        out.append(
            SeatInfo(
                seat_id=s.id,
                entity_id=s.entity_id,
                name=e.name if e else "某人",
                persona=(e.profile.persona if e and e.profile else ""),
                occupant_kind=s.occupant.kind,
            )
        )
    if seat_ids is not None:
        order = {sid: i for i, sid in enumerate(seat_ids)}
        out.sort(key=lambda x: order.get(x.seat_id, 999))
    return out


async def speaker_names(repos: Any, channel_id: str) -> dict[str, str]:
    seats = await repos.seats.by_channel(channel_id)
    ents = {e.id: e for e in await repos.entities.by_ids([s.entity_id for s in seats if s.entity_id])}
    out = {}
    for s in seats:
        if s.role == "driver":
            out[s.id] = "驱动席"
        else:
            e = ents.get(s.entity_id)
            out[s.id] = e.name if e else "某人"
    return out


def event_line(e: Any, names: dict[str, str]) -> str:
    who = (
        names.get(e.author.seat_id or "", "")
        if e.author.kind == "seat"
        else ("旁白" if e.author.kind == "driver" else "")
    )
    scope = f"（私下·{e.sub_channel_kind}）" if e.sub_channel_id else ""
    if e.kind == "speech":
        return f"{scope}{who}：「{e.content.text}」"
    if e.kind == "action":
        return f"{scope}{who}{e.content.text}"
    if e.kind == "narration":
        return f"{scope}（旁白）{e.content.text}"
    return f"{scope}[{e.kind}] {e.content.text}"


async def entity_index(repos: Any, world_id: str) -> list[str]:
    return [f"{e.name}({e.id})" for e in await repos.entities.list(world_id)]


async def build_digest(repos: Any, act_id: str, *, fact_limit: int = 40, recent: int = 3) -> StateDigest:
    act = await repos.acts.get(act_id)
    channel = await repos.channels.get(act.channel_id)
    lineage = await repos.acts.lineage_ids(act_id)
    depth = await repos.acts.depth_of(lineage)
    facts = await effective_on_lineage(repos, channel.world_id, channel.id, lineage)
    facts.sort(key=lambda f: (-(depth.get(f.born_act_id or "", 0)), f.id))
    records = await repos.act_records.by_ids([a for a in lineage if a != act_id])
    summaries = []
    for a in reversed([x for x in lineage if x != act_id]):
        rec = records.get(a)
        if rec and rec.summary:
            summaries.append(
                {
                    "depth": depth.get(a),
                    "achievement": [{"goal": x.goal, "status": x.status} for x in rec.summary.achievement],
                    "deviations": [{"kind": x.kind, "text": x.text} for x in rec.summary.deviations],
                }
            )
        if len(summaries) >= recent:
            break
    names = await speaker_names(repos, channel.id)
    events = await author_view_events(repos, [act_id])
    rec = await repos.act_records.get(act_id)
    scene = ""
    if act.scene:
        scene = " · ".join(x for x in (act.scene.time, act.scene.setting, act.scene.place) if x)
    title = f"{act_no_zh(act.depth)}{'·' + act.title if act.title else ''}"
    return StateDigest(
        effective_facts=[f.statement for f in facts[:fact_limit]],
        recent_summaries=summaries,
        # 内心独白不是台上发生的事：导演 / 旁白 / 驱动席的摘要里不放（20-agents.md §5）
        current_act_events=[event_line(e, names) for e in events if e.kind not in INNER_KINDS],
        cast=await seat_infos(repos, channel.id, list(rec.present_seat_ids) if rec else None),
        scene=f"{title} {scene}".strip(),
        entity_index=await entity_index(repos, channel.world_id),
    )


async def recipient_digest(
    repos: Any, act_id: str, seat: SeatInfo, base: StateDigest, *, fact_limit: int = 40
) -> StateDigest:
    """写给某一席的幕前指令用的摘要：设定只取这个角色知道的，本幕事件只取他看得见的，不带前几幕总结。

    导演本身是全知的（05-channel.md §2），但幕前指令会进收令者的 context——这里按收令者收窄，
    否则只有别人知道的秘密会经由指令漏给他（INV-1）。
    """
    act = await repos.acts.get(act_id)
    channel = await repos.channels.get(act.channel_id)
    lineage = await repos.acts.lineage_ids(act_id)
    depth = await repos.acts.depth_of(lineage)
    facts = (
        await facts_known_on_lineage(repos, channel.world_id, channel.id, lineage, seat.entity_id)
        if seat.entity_id
        else []
    )
    facts.sort(key=lambda f: (-(depth.get(f.born_act_id or "", 0)), f.id))
    names = await speaker_names(repos, channel.id)
    events = [
        e
        for e in await visible_events(repos, seat.seat_id, lineage, None)
        if e.act_id == act_id and e.kind not in INNER_KINDS
    ]
    return replace(
        base,
        effective_facts=[f.statement for f in facts[:fact_limit]],
        recent_summaries=[],
        current_act_events=[event_line(e, names) for e in events],
    )


async def public_digest(repos: Any, act_id: str, base: StateDigest, *, fact_limit: int = 40) -> StateDigest:
    """公屏旁白用的摘要：只有众所周知的设定与公屏上发生的事。旁白人人听得见，不能带出任何人的秘密（INV-1）。"""
    act = await repos.acts.get(act_id)
    channel = await repos.channels.get(act.channel_id)
    lineage = await repos.acts.lineage_ids(act_id)
    depth = await repos.acts.depth_of(lineage)
    facts = [
        f
        for f in await effective_on_lineage(repos, channel.world_id, channel.id, lineage)
        if f.knowledge.scope == "common"
    ]
    facts.sort(key=lambda f: (-(depth.get(f.born_act_id or "", 0)), f.id))
    names = await speaker_names(repos, channel.id)
    events = [
        e for e in await author_view_events(repos, [act_id]) if e.sub_channel_id is None and e.kind not in INNER_KINDS
    ]
    return replace(
        base,
        effective_facts=[f.statement for f in facts[:fact_limit]],
        recent_summaries=[],
        current_act_events=[event_line(e, names) for e in events],
    )
