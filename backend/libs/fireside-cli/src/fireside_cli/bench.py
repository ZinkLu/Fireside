"""固定方向验证台：同一起点分歧、长程观测和连续原文对照；报告只含观测值（INV-8）。"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast
from uuid import uuid4

from fireside_kernel.errors import ErrorCode, PreconditionFailed, ValidationError
from fireside_kernel.ids import ActId, BranchId, ChannelId, FactId, SeatId, TaskId, WorldId
from fireside_llm import CallContext, QuoteItem, QuotePlan, UsageAggregate, UsageQuery, UsageRecord
from fireside_llm.types import ModalityAggregate, PurposeAggregate
from fireside_memory.domain.retrieval import cosine
from fireside_rehearsal.domain.model import AdvanceTask, Axis, Direction, Granularity, Summary
from fireside_rehearsal.domain.ports import StateDigest
from fireside_rehearsal.domain.rules import axis_values
from fireside_samples.models import BenchDirection

from fireside_cli.bench_continuity import GuardedActor, install_offline_responders
from fireside_cli.bench_observations import (
    ContinuousActorHarness,
    ContinuousHydrationHarness,
    ObservingActor,
    TurnObservation,
)

if TYPE_CHECKING:
    from fireside_channel.domain.model import Event
    from fireside_server.composition import InstalledSample
    from fireside_server.container import Container
    from fireside_world.domain.model import Fact

logger = logging.getLogger(__name__)
BenchMode = Literal["foundation", "persona-drift", "context-growth", "hydration-fidelity"]
StateKey = tuple[str, str, str, str]


@dataclass(frozen=True, kw_only=True)
class ActObservation:
    channel_id: ChannelId
    branch_id: BranchId
    act_id: ActId
    depth: int
    direction: BenchDirection
    actual_direction: str
    events: tuple[Event, ...]
    summary: Summary | None
    state: tuple[StateKey, ...]
    effective_fact_ids: tuple[FactId, ...]


@dataclass(frozen=True, kw_only=True)
class FixedDriver:
    """示例里的固定方向，代替现场拟方向；不发起模型调用。"""

    direction: BenchDirection

    async def propose_direction(self, kind: str, digest: StateDigest, attribution: CallContext) -> Direction:
        if kind not in ("destination", "obstacle") or self.direction.granularity not in ("intent", "scene"):
            raise ValidationError("固定 bench 方向的模式或粒度无效")
        axis_values(self.direction.axis)  # cost 轴需要在场名单，本版本固定序列不允许 cost。
        return Direction(
            text=f"{self.direction.text}\n分歧方向：{self.direction.axis}；选择：{self.direction.axis_value}。",
            kind=cast(Literal["destination", "obstacle"], kind),
            granularity=cast(Granularity, self.direction.granularity),
            axis=cast(Axis, self.direction.axis),
        )


async def _prepare(c: Container, sample: str) -> InstalledSample:
    from fireside_channel.application import ChannelService
    from fireside_channel.domain.model import Occupant
    from fireside_rehearsal.application import ActService
    from fireside_server.composition import CompositionService
    from fireside_store import transaction_scope

    ids, _ = await (await c.load(CompositionService)).install_sample(sample, fresh=True)
    async with transaction_scope():
        await (await c.load(ActService)).discard_draft(ActId(ids.act_id))
        driver = await c.repos.seats.driver_seat(ChannelId(ids.channel_id))
        await (await c.load(ChannelService)).change_occupant(SeatId(driver.id), Occupant(kind="agent"))
    return ids


async def _spent(c: Container, channel_ids: Sequence[ChannelId]) -> int:
    return sum([(await c.repos.usage.aggregate(UsageQuery(channel_id=i))).cost_usd_micros for i in channel_ids])


async def _advance(
    c: Container, branch_id: BranchId, direction: BenchDirection, budget: int | None
) -> AdvanceTask | None:
    from fireside_rehearsal.application import AdvanceService
    from fireside_store import transaction_scope

    executor = await c.advance_executor()
    original = executor.driver
    executor.driver = FixedDriver(direction=direction)
    try:
        async with transaction_scope():
            task = await (await c.load(AdvanceService)).create_advance(
                branch_id, acts=1, budget_usd_micros=budget, auto_commit=True
            )
        return await executor.execute(TaskId(task.id))
    finally:
        executor.driver = original


async def _observe(
    c: Container, ids: InstalledSample, branch: BranchId, act: ActId, d: BenchDirection
) -> ActObservation:
    from fireside_world.application import WorldQueryService

    record = await c.repos.act_records.get(act)
    node = await c.repos.acts.get(act)
    facts = await (await c.load(WorldQueryService)).effective_facts_query(
        WorldId(ids.world_id), ChannelId(ids.channel_id), act
    )
    names = {e.id: e.name for e in await c.repos.entities.list(WorldId(ids.world_id))}
    # 新安装会重写实体 id；跨副本对照以稳定实体名归一化，不把 ULID 差异算作状态差异。
    state: list[StateKey] = []
    for candidate in record.summary.candidates if record and record.summary else ():
        triple = candidate.structured
        if triple:
            obj = names.get(triple.object, triple.object) if isinstance(triple.object, str) else triple.object_key()
            state.append((names.get(triple.subject, triple.subject), triple.predicate, obj, triple.qualifier or ""))
    return ActObservation(
        channel_id=ChannelId(ids.channel_id),
        branch_id=branch,
        act_id=act,
        depth=node.depth if node else d.depth,
        direction=d,
        actual_direction=record.direction.text if record and record.direction else "",
        events=tuple(await c.repos.events.by_acts([act])),
        summary=record.summary if record else None,
        state=tuple(sorted(set(state))),
        effective_fact_ids=tuple(FactId(f.id) for f in facts),
    )


async def _sequence(
    c: Container,
    ids: InstalledSample,
    branch: BranchId,
    directions: Sequence[BenchDirection],
    channel_ids: Sequence[ChannelId],
    budget: int | None,
    observations: list[ActObservation],
    tasks: list[AdvanceTask],
) -> bool:
    for direction in directions:
        remaining = None if budget is None else max(0, budget - await _spent(c, channel_ids))
        task = await _advance(c, branch, direction, remaining)
        if task is not None:
            tasks.append(task)
            for act in task.done_act_ids:
                observations.append(await _observe(c, ids, branch, ActId(act), direction))
        if task is None or task.status != "succeeded":
            logger.warning("bench truncated branch=%s depth=%d task=%s", branch, direction.depth, task)
            return True
        logger.info("bench act complete branch=%s depth=%d", branch, direction.depth)
    return False


async def _directions(sample: str, acts: int) -> tuple[BenchDirection, ...]:
    from fireside_samples import load

    bundle = await load(sample)
    rows: dict[int, BenchDirection] = (
        {d.depth: d for d in bundle.bench_directions.directions} if bundle.bench_directions else {}
    )
    if acts < 1 or acts > 50 or set(range(1, acts + 1)) - rows.keys():
        raise ValidationError("示例需要每幕一条固定 bench 方向，幕数须为 1–50", {"sample": sample, "acts": acts})
    return tuple(rows[i] for i in range(1, acts + 1))


async def _fork_directions(sample: str, axis: str, depth: int) -> tuple[BenchDirection, BenchDirection]:
    from fireside_samples import load

    bundle = await load(sample)
    declared = (
        next((f for f in bundle.bench_directions.forks if f.axis == axis), None) if bundle.bench_directions else None
    )
    if declared is None or len(declared.choices) < 2:
        raise ValidationError("示例未声明这个轴的固定对比方向", {"sample": sample, "axis": axis})
    chosen = declared.choices[:2]
    if len({d.axis_value for d in chosen}) != 2 or any(d.axis_value not in axis_values(axis) for d in chosen):
        raise ValidationError("对比方向必须使用同一轴的两种有效取值")
    a, b = (
        BenchDirection(depth=depth, axis=axis, axis_value=d.axis_value, text=f"{declared.context}\n{d.text}")
        for d in chosen
    )
    return a, b


async def _persona(
    c: Container, observations: Sequence[ActObservation], channel_ids: Sequence[ChannelId], budget: int | None
) -> tuple[list[dict[str, object]], list[dict[str, object]], bool]:
    curve: list[dict[str, object]] = []
    counts: list[dict[str, object]] = []
    truncated = False
    for act in observations:
        speeches = [e for e in act.events if e.kind == "speech" and e.author.seat_id]
        counts.extend(
            {"branch_id": act.branch_id, "depth": act.depth, "seat": seat, "count": len(es)}
            for seat, es in _groups(speeches).items()
        )
        if len(speeches) < 2:
            continue
        channel = await c.repos.channels.get(act.channel_id)
        ctx = CallContext(
            world_id=channel.world_id if channel else None,
            channel_id=act.channel_id,
            branch_id=act.branch_id,
            act_id=act.act_id,
        )
        quote = await c.gateway.quote(QuotePlan(items=(QuoteItem(purpose="embed", count=len(speeches)),)), ctx)
        if budget is not None and await _spent(c, channel_ids) + quote.total_usd_micros > budget:
            truncated = True
            break
        vectors = await c.gateway.embed([e.content.text for e in speeches], ctx=ctx)
        intra: list[float] = []
        inter: list[float] = []
        for i, a in enumerate(speeches):
            for j in range(i + 1, len(speeches)):
                distance = 1.0 - cosine(vectors[i], vectors[j])
                (intra if a.author.seat_id == speeches[j].author.seat_id else inter).append(distance)
        mean_intra = sum(intra) / len(intra) if intra else None
        mean_inter = sum(inter) / len(inter) if inter else None
        curve.append(
            {
                "branch_id": act.branch_id,
                "depth": act.depth,
                "intra_distance": mean_intra,
                "inter_distance": mean_inter,
                "intra_over_inter": mean_intra / mean_inter if mean_intra is not None and mean_inter else None,
                "intra_pairs": len(intra),
                "inter_pairs": len(inter),
            }
        )
    return curve, counts, truncated


def _groups(events: Sequence[Event]) -> dict[SeatId, list[Event]]:
    out: dict[SeatId, list[Event]] = {}
    for event in events:
        if event.author.seat_id:
            out.setdefault(SeatId(event.author.seat_id), []).append(event)
    return out


async def _early_recall(c: Container, observations: Sequence[ActObservation]) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for branch in dict.fromkeys(a.branch_id for a in observations):
        final = max((a for a in observations if a.branch_id == branch), key=lambda a: a.depth)
        lineage = await c.repos.acts.lineage(ActId(final.act_id))
        early = {a.id for a in lineage if 1 <= a.depth <= 3}
        channel = await c.repos.channels.get(final.channel_id)
        facts: Sequence[Fact] = await c.repos.facts.by_world(WorldId(channel.world_id)) if channel else ()
        born = {f.id for f in facts if f.channel_id == final.channel_id and f.born_act_id in early}
        initial = {f.id for f in facts if f.layer == "world" and f.born_act_id is None}
        invoked = set(final.summary.facts_invoked) if final.summary else set()
        out.append(
            {
                "branch_id": branch,
                "depth": final.depth,
                "early_facts_born": len(born),
                "early_facts_invoked": len(invoked & born),
                "invoked_fact_ids": sorted(invoked & born),
                "initial_facts_available": len(initial),
                "initial_facts_invoked": len(invoked & initial),
                "initial_invoked_fact_ids": sorted(invoked & initial),
            }
        )
    return out


def _write_report(out: Path, mode: BenchMode, report: dict[str, Any]) -> list[str]:
    """线上报告 JSON 允许开放指标形状；在线程内写盘，时间戳+随机后缀与 x 防覆盖。"""
    out.mkdir(parents=True, exist_ok=True)
    model = re.sub(r"[^A-Za-z0-9._-]+", "-", "-".join(report["meta"]["models_used"]))[:60] or "none"
    stem = f"{time.strftime('%Y%m%d-%H%M%S')}-{mode}-{model}-{uuid4().hex[:8]}"
    json_path, markdown_path = out / f"{stem}.json", out / f"{stem}.md"
    files = [str(json_path), str(markdown_path)]
    report["files"] = files
    with json_path.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2, default=str)
    lines = ["## 规格", "", "| 字段 | 观测值 |", "|---|---|"]
    lines.extend(f"| {key} | {value} |" for key, value in report["meta"]["spec"].items())
    lines += ["", "## 观测", "", "| 指标 | 观测值 |", "|---|---|"]
    for key, value in report["metrics"].items():
        for row in value if isinstance(value, list) else [value]:
            lines.append(f"| {key} | {json.dumps(row, ensure_ascii=False, default=str)} |")
    lines += ["", "## 用量", "", json.dumps(report["usage"], ensure_ascii=False, default=str)]
    lines += ["", "## 产物", "", json.dumps(report["artifacts"], ensure_ascii=False, default=str)]
    with markdown_path.open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines))
    return files


def _usage(records: Sequence[UsageRecord]) -> UsageAggregate:
    # 通道合集账本：每条真实记录一次，含失败调用、memory 和 bench 嵌入。
    purposes: dict[str, list[UsageRecord]] = {}
    modalities: dict[str, list[UsageRecord]] = {}
    for record in records:
        purposes.setdefault(record.purpose, []).append(record)
        modalities.setdefault(record.modality, []).append(record)
    return UsageAggregate(
        calls=len(records),
        tokens_in=sum(r.tokens_in for r in records),
        tokens_out=sum(r.tokens_out for r in records),
        cost_usd_micros=sum(r.cost_usd_micros for r in records),
        cost_unknown=any(r.cost_unknown for r in records),
        by_purpose=tuple(
            PurposeAggregate(
                purpose=purpose,
                calls=len(rows),
                tokens_in=sum(r.tokens_in for r in rows),
                tokens_out=sum(r.tokens_out for r in rows),
                cost_usd_micros=sum(r.cost_usd_micros for r in rows),
            )
            for purpose, rows in sorted(purposes.items())
        ),
        by_modality=tuple(
            ModalityAggregate(
                modality=rows[0].modality,
                calls=len(rows),
                units=sum(r.units for r in rows),
                cost_usd_micros=sum(r.cost_usd_micros for r in rows),
            )
            for _, rows in sorted(modalities.items())
        ),
    )


def _hydration_metrics(
    turns: Sequence[TurnObservation], records: Sequence[UsageRecord], depths: Mapping[ActId, int]
) -> list[dict[str, object]]:
    calls: dict[tuple[str, str], list[UsageRecord]] = {}
    for record in sorted(records, key=lambda r: (r.ts, r.id)):
        if record.purpose == "actor_turn" and record.run_id and record.seat_id:
            calls.setdefault((record.run_id, record.seat_id), []).append(record)
    positions: dict[tuple[str, str], int] = {}
    out: list[dict[str, object]] = []
    for turn in turns:
        key = (turn.run_id, turn.seat_id)
        position = positions.get(key, 0)
        positions[key] = position + 1
        records_for_seat = calls.get(key, [])
        record = records_for_seat[position] if position < len(records_for_seat) else None
        out.append(
            {
                "branch_id": turn.branch_id,
                "act_id": turn.act_id,
                "depth": depths.get(turn.act_id),
                "seat": turn.seat_id,
                "tokens_in": record.tokens_in if record else None,
                "hydration_tokens": turn.hydration_tokens,
                "prompt_tokens_estimate": turn.prompt_tokens_estimate,
                "context_window": turn.context_window,
                "truncated": turn.truncated,
            }
        )
    return out


async def run_bench(  # noqa: C901 - 四种流程共享序列、预算、观测器；指标在独立函数中
    c: Container,
    *,
    mode: BenchMode,
    sample: str,
    acts: int,
    fork_at: int,
    budget_usd_micros: int | None,
    out_dir: Path,
    confirm: bool,
    axis: str = "information",
    continuity_guard: bool = False,
) -> dict[str, Any]:
    """在隔离示例副本中执行，返回可归档开放 JSON。真实模型效果不由离线自检判定。"""
    from fireside_insight.application import CompareService
    from fireside_rehearsal.application import AdvanceService
    from fireside_store import transaction_scope
    from fireside_timeline.application import TimelineService

    directions = await _directions(sample, acts)
    if mode == "foundation" and not 1 <= fork_at < acts:
        raise ValidationError("分岔位置须在首幕之后、末幕之前")
    divergence = await _fork_directions(sample, axis, fork_at + 1) if mode == "foundation" else ()
    if budget_usd_micros is not None and budget_usd_micros < 0:
        raise ValidationError("预算不能为负数")
    if not confirm:
        raise PreconditionFailed(ErrorCode.E_VALIDATION, "bench 会安装隔离示例并按预算调用生成服务；确认请加 --yes")
    started = c.clock.now().isoformat()
    ids = await _prepare(c, sample)
    channel_ids = [ChannelId(ids.channel_id)]
    observations: list[ActObservation] = []
    tasks: list[AdvanceTask] = []
    run_executor = await c.run_executor()
    actor = run_executor.actor
    hydration = run_executor.hydration
    guarded: GuardedActor | None = None
    if continuity_guard:
        install_offline_responders()
        guarded = GuardedActor(actor=actor, container=c, gateway=c.gateway)
    observer = ObservingActor(actor=guarded if guarded is not None else actor, gateway=c.gateway)
    run_executor.actor = observer
    metrics: dict[str, Any] = {}
    branch_ids = [BranchId(ids.branch_id)]
    # 固定隔离实验设置；当前 AdvanceExecutor 不触发 HTTP 手动定稿后的预热钩子。
    prewarm = c.config.memory.prewarm
    c.config.memory.prewarm = False
    try:
        quote = await (await c.load(AdvanceService)).quote_advance(BranchId(ids.branch_id), acts)
        if mode == "foundation":
            truncated = await _sequence(
                c, ids, branch_ids[0], directions[:fork_at], channel_ids, budget_usd_micros, observations, tasks
            )
            timeline = await c.load(TimelineService)
            root = await timeline.get_branch(branch_ids[0])
            if root.tip_act_id is not None and not truncated:
                async with transaction_scope():
                    alt = await timeline.branch_from(ActId(root.tip_act_id), name="固定对照线", force=True)
                branch_ids.append(BranchId(alt.id))
                for branch, first in zip(branch_ids, divergence, strict=True):
                    truncated |= await _sequence(
                        c,
                        ids,
                        branch,
                        (first, *directions[fork_at + 1 :]),
                        channel_ids,
                        budget_usd_micros,
                        observations,
                        tasks,
                    )
                comparison = await (await c.load(CompareService)).compare(
                    ChannelId(ids.channel_id), branch_ids[0], branch_ids[1], config=c.config.insight
                )
                metrics.update(
                    decay_series=[asdict(d) for d in comparison.per_depth_diff],
                    fork_act_id=comparison.fork_act_id,
                    terminal_diff_entities=len(comparison.terminal_diffs),
                )
        else:
            truncated = await _sequence(
                c, ids, branch_ids[0], directions, channel_ids, budget_usd_micros, observations, tasks
            )
        turns = list(observer.turns)
        if mode == "hydration-fidelity":
            baseline = await _prepare(c, sample)
            channel_ids.append(ChannelId(baseline.channel_id))
            branch_ids.append(BranchId(baseline.branch_id))
            continuous = ContinuousActorHarness(actor=actor, container=c)
            run_executor.actor = continuous
            run_executor.hydration = await c.load(ContinuousHydrationHarness)
            a = list(observations)
            truncated |= await _sequence(
                c, baseline, branch_ids[1], directions, channel_ids, budget_usd_micros, observations, tasks
            )
            b = [o for o in observations if o.channel_id == baseline.channel_id]
            turns.extend(continuous.turns)
            by_depth = {o.depth: o for o in b}
            metrics["state_diff_per_depth"] = [
                {
                    "depth": o.depth,
                    "count": len(set(o.state) ^ set(by_depth[o.depth].state)),
                    "a": o.state,
                    "b": by_depth[o.depth].state,
                }
                for o in a
                if o.depth in by_depth
            ]
            for label, group in (("a", a), ("b", b)):
                metrics[f"fact_candidates_{label}"] = sum(len(o.summary.candidates) for o in group if o.summary)
                metrics[f"usage_{label}"] = asdict(
                    await c.repos.usage.aggregate(UsageQuery(channel_id=channel_ids[0 if label == "a" else 1]))
                )
            metrics["continuous_harness"] = "full_visible_transcript"
        persona, speech_counts, embed_truncated = await _persona(c, observations, channel_ids, budget_usd_micros)
        truncated |= embed_truncated
        metrics["intra_over_inter"] = persona
        metrics["speech_counts"] = speech_counts
        metrics["early_fact_recall"] = await _early_recall(c, observations)
        metrics["terminal_state_sizes"] = [
            {"branch_id": branch, "structured": len(last.state), "effective_facts": len(last.effective_fact_ids)}
            for branch in branch_ids
            if (last := next((o for o in reversed(observations) if o.branch_id == branch), None)) is not None
        ]
        # 按隔离通道的实际账本条数读全，含失败与辅助调用；不能先筛 run 或用固定条数上限。
        records: list[UsageRecord] = []
        for channel in channel_ids:
            query = UsageQuery(channel_id=channel)
            total = await c.repos.usage.aggregate(query)
            records.extend(await c.repos.usage.list(query, limit=total.calls))
        if mode == "hydration-fidelity":
            for label, channel in zip(("a", "b"), channel_ids, strict=True):
                metrics[f"usage_{label}"] = asdict(_usage([r for r in records if r.channel_id == channel]))
        # 失败幕仍有已装填的角色回合与实际账本，但不在 done_act_ids / 定稿观测中。
        # 从持久幕节点取深度，保留失败回合，避免截断报告被 KeyError 覆盖。
        turn_acts = await c.repos.acts.by_ids(dict.fromkeys(t.act_id for t in turns))
        metrics["hydration_tokens"] = _hydration_metrics(turns, records, {a.id: a.depth for a in turn_acts})
        metrics["budget_hits"] = len({t.act_id for t in turns if t.truncated})
        report: dict[str, Any] = {
            "meta": {
                "spec": {
                    "mode": mode,
                    "sample": sample,
                    "acts": acts,
                    "fork_at": fork_at,
                    "memory_prewarm": False,
                    "axis": axis,
                    "budget_usd_micros": budget_usd_micros,
                    "continuity_guard": continuity_guard,
                },
                "started_at": started,
                "ended_at": c.clock.now().isoformat(),
                "models_used": sorted({f"{r.provider}:{r.model}" for r in records}),
                "offline": all(r.provider == "test" for r in records),
                "quote": asdict(quote),
                "direction_source": "sample.bench_directions",
                "divergence": [d.model_dump() for d in divergence],
            },
            "metrics": metrics,
            "artifacts": {"channel_ids": channel_ids, "branch_ids": branch_ids},
            "usage": asdict(_usage(records)),
            "ledger": [asdict(r) for r in records],
            "truncated": truncated,
            "raw": {
                "acts": [{**asdict(o), "direction": o.direction.model_dump()} for o in observations],
                "turns": [asdict(t) for t in turns],
                "tasks": [asdict(t) for t in tasks],
                "guards": [asdict(g) for g in guarded.guards] if guarded is not None else [],
            },
        }
        report["files"] = await asyncio.to_thread(_write_report, out_dir, mode, report)
        return report
    finally:
        c.config.memory.prewarm = prewarm
        run_executor.actor = actor
        run_executor.hydration = hydration


async def run_foundation(
    c: Container,
    *,
    sample: str,
    acts: int,
    fork_at: int,
    budget_usd_micros: int | None,
    out_dir: Path,
    confirm: bool,
    axis: str = "information",
    continuity_guard: bool = False,
) -> dict[str, Any]:
    return await run_bench(
        c,
        mode="foundation",
        sample=sample,
        acts=acts,
        fork_at=fork_at,
        budget_usd_micros=budget_usd_micros,
        out_dir=out_dir,
        confirm=confirm,
        axis=axis,
        continuity_guard=continuity_guard,
    )
