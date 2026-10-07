"""三个规范性查询的纯函数（03-domain-model.md §11.2 / §11.3 / §11.10）。只接收已加载的集合，不碰仓储。"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from fireside_kernel.ids import ActId, ChannelId, EntityId, FactId

from fireside_world.domain.model import Fact, FactTermination


def effective_facts(
    facts: Iterable[Fact],
    terminations: Iterable[FactTermination],
    channel_id: ChannelId | None,
    lineage: Sequence[ActId],
) -> list[Fact]:
    lin = set(lineage)
    candidates = {
        f.id: f
        for f in facts
        if f.layer == "world" or (f.layer == "channel" and f.channel_id == channel_id and f.born_act_id in lin)
    }
    killed = {t.fact_id for t in terminations if t.fact_id in candidates and (t.act_id is None or t.act_id in lin)}
    return [f for i, f in candidates.items() if i not in killed]


def terminated_on_lineage(
    terminations: Iterable[FactTermination], lineage: Sequence[ActId]
) -> dict[FactId, FactTermination]:
    """fact_id → 落在血统上的那条终止（全局终止优先）。"""
    lin = set(lineage)
    out: dict[FactId, FactTermination] = {}
    for t in terminations:
        if t.act_id is None or t.act_id in lin:
            if t.fact_id not in out or t.act_id is None:
                out[t.fact_id] = t
    return out


def module_facts(facts: Iterable[Fact], terminations: Iterable[FactTermination]) -> list[Fact]:
    """模组出生值：忽略 event / resolution 终止，尊重 revision / retract（D-005）。"""
    base = {f.id: f for f in facts if f.layer == "world"}
    killed = {t.fact_id for t in terminations if t.fact_id in base and t.cause in ("revision", "retract")}
    out = [f for i, f in base.items() if i not in killed]
    out.sort(
        key=lambda f: (
            0 if f.presentation == "boxed" else 1,
            f.structured.subject if f.structured else "~",
            f.created_at,
            f.id,
        )
    )
    return out


def facts_known(effective: Iterable[Fact], entity_id: EntityId) -> list[Fact]:
    return [f for f in effective if f.knowledge.knows(entity_id)]
