"""地基验证台 ``bench foundation``（16-cli-and-samples.md §4.4）。报告只含观测值，没有结论节（INV-8）。"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fireside_kernel.errors import ErrorCode, PreconditionFailed

if TYPE_CHECKING:
    from fireside_rehearsal.domain.model import AdvanceTask
    from fireside_server.container import Container

logger = logging.getLogger(__name__)


async def _advance(c: Container, branch_id: str, acts: int, budget: int) -> AdvanceTask | None:
    from fireside_rehearsal.application import AdvanceService
    from fireside_store import transaction_scope

    advances = await c.load(AdvanceService)
    async with transaction_scope():
        task = await advances.create_advance(branch_id, acts=acts, budget_usd_micros=budget, auto_commit=True)
    return await (await c.advance_executor()).execute(task.id)


async def run_foundation(
    c: Container, *, sample: str, acts: int, fork_at: int, budget_usd_micros: int, out_dir: Path, confirm: bool
) -> dict[str, Any]:
    """返回的报告是要写成 JSON / Markdown 的产物（线上格式），所以是字典。"""
    from fireside_channel.application import ChannelService
    from fireside_channel.domain.model import Occupant
    from fireside_insight.application import CompareService
    from fireside_llm import UsageQuery
    from fireside_rehearsal.application import ActService, AdvanceService
    from fireside_server.composition import CompositionService
    from fireside_store import transaction_scope
    from fireside_timeline.application import TimelineService

    timeline = await c.load(TimelineService)
    started = time.strftime("%Y-%m-%dT%H:%M:%S")
    ids, _ = await (await c.load(CompositionService)).install_sample(sample, fresh=True)
    async with transaction_scope():
        await (await c.load(ActService)).discard_draft(ids.act_id)
        driver = await c.repos.seats.driver_seat(ids.channel_id)
        await (await c.load(ChannelService)).change_occupant(driver.id, Occupant(kind="agent"))
    total = 0
    try:
        q = await (await c.load(AdvanceService)).quote_advance(ids.branch_id, acts)
        total = q.total_usd_micros * 2
    except Exception:  # noqa: BLE001
        logger.debug("bench quote failed", exc_info=True)
    logger.info("bench foundation quote ≈ %d usd_micros", total)
    if not confirm:
        raise PreconditionFailed(ErrorCode.E_VALIDATION, f"预计花费约 {total / 1e6:.2f} USD；确认请加 --yes")
    first = await _advance(c, ids.branch_id, fork_at, budget_usd_micros)
    truncated = first is None or first.status != "succeeded"
    async with transaction_scope():
        b = await timeline.get_branch(ids.branch_id)
        if b.tip_act_id is None:
            raise PreconditionFailed(ErrorCode.E_VALIDATION, "主线还没有定稿的幕，无法分岔")
        alt = await timeline.branch_from(b.tip_act_id, name="对照线", force=True)
    remaining = max(0, acts - fork_at)
    r1 = await _advance(c, ids.branch_id, remaining, budget_usd_micros // 2)
    r2 = await _advance(c, alt.id, remaining, budget_usd_micros // 2)
    truncated = truncated or any(r is None or r.status != "succeeded" for r in (r1, r2))
    cmp = await (await c.load(CompareService)).compare(ids.channel_id, ids.branch_id, alt.id, config=c.config.insight)
    usage = await c.repos.usage.aggregate(UsageQuery(channel_id=ids.channel_id))
    report: dict[str, Any] = {
        "meta": {
            "spec": {"sample": sample, "acts": acts, "fork_at": fork_at, "budget_usd_micros": budget_usd_micros},
            "started_at": started,
            "ended_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "models_used": c.config.llm.model or "routing",
        },
        "metrics": {
            "decay_series": [asdict(d) for d in cmp.per_depth_diff],
            "fork_act_id": cmp.fork_act_id,
            "terminal_diff_entities": len(cmp.terminal_diffs),
        },
        "artifacts": {"channel_id": ids.channel_id, "branch_ids": [ids.branch_id, alt.id]},
        "usage": asdict(usage),
        "truncated": truncated,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = out_dir / f"{time.strftime('%Y%m%d-%H%M')}-foundation"
    stem.with_suffix(".json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    lines = ["## 规格", f"- 示例：{sample}；幕数：{acts}；分岔于第 {fork_at} 幕", "", "## 观测"]
    lines += [f"- 第 {d.depth} 幕差异 {d.count} 条" for d in cmp.per_depth_diff]
    lines += ["", "## 用量", f"- {report['usage']}", "", "## 产物", f"- {report['artifacts']}"]
    stem.with_suffix(".md").write_text("\n".join(lines), encoding="utf-8")
    report["files"] = [str(stem.with_suffix(".json")), str(stem.with_suffix(".md"))]
    return report
