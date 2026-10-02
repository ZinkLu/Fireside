"""地基验证台 ``bench foundation``（16-cli-and-samples.md §4.4）。报告只含观测值，没有结论节（INV-8）。"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fireside_kernel.errors import ErrorCode, PreconditionFailed

logger = logging.getLogger(__name__)


async def _advance(c: Any, branch_id: str, acts: int, budget: int) -> Any:
    from fireside_rehearsal.application.advance import create_advance
    from fireside_store import transaction_scope

    async with transaction_scope():
        task = await create_advance(c.repos, branch_id, acts=acts, budget_usd_micros=budget, auto_commit=True)
    return await c.advance_executor.execute(task.id)


async def run_foundation(
    c: Any, *, sample: str, acts: int, fork_at: int, budget_usd_micros: int, out_dir: Path, confirm: bool
) -> dict[str, Any]:
    """返回的报告是要写成 JSON / Markdown 的产物（线上格式），所以是字典。"""
    import fireside_insight as ins
    from fireside_channel.application import channels as ch
    from fireside_channel.domain.model import Occupant
    from fireside_llm import UsageQuery
    from fireside_rehearsal.application.acts import discard_draft
    from fireside_rehearsal.application.advance import quote_advance
    from fireside_server.composition import install_sample
    from fireside_store import transaction_scope
    from fireside_timeline.application import service as tl

    started = time.strftime("%Y-%m-%dT%H:%M:%S")
    ids, _ = await install_sample(c, sample, fresh=True)
    async with transaction_scope():
        await discard_draft(c.repos, ids.act_id)
        driver = await c.repos.seats.driver_seat(ids.channel_id)
        await ch.change_occupant(c.repos, driver.id, Occupant(kind="agent"))
    total = 0
    try:
        q = await quote_advance(c.repos, ids.branch_id, acts, gateway=c.gateway)
        total = q.total_usd_micros * 2
    except Exception:  # noqa: BLE001
        logger.debug("bench quote failed", exc_info=True)
    logger.info("bench foundation quote ≈ %d usd_micros", total)
    if not confirm:
        raise PreconditionFailed(ErrorCode.E_VALIDATION, f"预计花费约 {total / 1e6:.2f} USD；确认请加 --yes")
    first = await _advance(c, ids.branch_id, fork_at, budget_usd_micros)
    truncated = first.status != "succeeded"
    async with transaction_scope():
        b = await tl.get_branch(c.repos, ids.branch_id)
        if b.tip_act_id is None:
            raise PreconditionFailed(ErrorCode.E_VALIDATION, "主线还没有定稿的幕，无法分岔")
        alt = await tl.branch_from(c.repos, b.tip_act_id, name="对照线", force=True)
    remaining = max(0, acts - fork_at)
    r1 = await _advance(c, ids.branch_id, remaining, budget_usd_micros // 2)
    r2 = await _advance(c, alt.id, remaining, budget_usd_micros // 2)
    truncated = truncated or r1.status != "succeeded" or r2.status != "succeeded"
    cmp = await ins.compare(c.repos, ids.channel_id, ids.branch_id, alt.id, config=c.config.insight)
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
