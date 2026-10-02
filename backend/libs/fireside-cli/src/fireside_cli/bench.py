"""地基验证台 ``bench foundation``（16-cli-and-samples.md §4.4）。报告只含观测值，没有结论节（INV-8）。"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from fireside_kernel.errors import ErrorCode, PreconditionFailed

logger = logging.getLogger(__name__)


def _advance(c: Any, branch_id: str, acts: int, budget: int) -> Any:
    from fireside_rehearsal.application.advance import create_advance

    with c.uow() as u:
        task = create_advance(u, branch_id, acts=acts, budget_usd_micros=budget, auto_commit=True)
        u.commit()
    return c.advance_executor.execute(task.id)


def run_foundation(
    c: Any, *, sample: str, acts: int, fork_at: int, budget_usd_micros: int, out_dir: Path, confirm: bool
) -> dict[str, Any]:
    import fireside_insight as ins
    from fireside_channel.application import channels as ch
    from fireside_channel.domain.model import Occupant
    from fireside_rehearsal.application.acts import discard_draft
    from fireside_server.composition import install_sample
    from fireside_timeline.application import service as tl

    started = time.strftime("%Y-%m-%dT%H:%M:%S")
    ids, _ = install_sample(c, sample, fresh=True)
    with c.uow() as u:
        discard_draft(u, ids["act_id"])
        driver = u.seats.driver_seat(ids["channel_id"])
        ch.change_occupant(u, driver.id, Occupant(kind="agent"))
        u.commit()
    q = None
    try:
        from fireside_rehearsal.application.advance import quote_advance

        with c.uow(readonly=True) as u:
            q = quote_advance(u, ids["branch_id"], acts, gateway=c.gateway)
    except Exception:  # noqa: BLE001
        logger.debug("bench quote failed", exc_info=True)
    total = int(getattr(q, "total_usd_micros", 0) or 0) * 2
    logger.info("bench foundation quote ≈ %d usd_micros", total)
    if not confirm:
        raise PreconditionFailed(ErrorCode.E_VALIDATION, f"预计花费约 {total / 1e6:.2f} USD；确认请加 --yes")
    first = _advance(c, ids["branch_id"], fork_at, budget_usd_micros)
    truncated = first.status != "succeeded"
    with c.uow() as u:
        b = tl.get_branch(u, ids["branch_id"])
        alt = tl.branch_from(u, b.tip_act_id, name="对照线", force=True)
        u.commit()
    remaining = max(0, acts - fork_at)
    r1 = _advance(c, ids["branch_id"], remaining, budget_usd_micros // 2)
    r2 = _advance(c, alt.id, remaining, budget_usd_micros // 2)
    truncated = truncated or r1.status != "succeeded" or r2.status != "succeeded"
    with c.uow(readonly=True) as u:
        cmp = ins.compare(u, ids["channel_id"], ids["branch_id"], alt.id, config=c.config.insight)
        usage = u.usage.aggregate(channel_id=ids["channel_id"])
    cmp_d = asdict(cmp) if is_dataclass(cmp) else cmp
    report = {
        "meta": {
            "spec": {"sample": sample, "acts": acts, "fork_at": fork_at, "budget_usd_micros": budget_usd_micros},
            "started_at": started,
            "ended_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "models_used": c.config.llm.model or "routing",
        },
        "metrics": {
            "decay_series": cmp_d.get("per_depth_diff", []),
            "fork_act_id": cmp_d.get("fork_act_id"),
            "terminal_diff_entities": len(cmp_d.get("terminal_diffs", [])),
        },
        "artifacts": {"channel_id": ids["channel_id"], "branch_ids": [ids["branch_id"], alt.id]},
        "usage": asdict(usage) if is_dataclass(usage) else usage,
        "truncated": truncated,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = out_dir / f"{time.strftime('%Y%m%d-%H%M')}-foundation"
    stem.with_suffix(".json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    lines = ["## 规格", f"- 示例：{sample}；幕数：{acts}；分岔于第 {fork_at} 幕", "", "## 观测"]
    for d in report["metrics"]["decay_series"]:
        lines.append(f"- 第 {d.get('depth')} 幕差异 {d.get('count')} 条")
    lines += ["", "## 用量", f"- {report['usage']}", "", "## 产物", f"- {report['artifacts']}"]
    stem.with_suffix(".md").write_text("\n".join(lines), encoding="utf-8")
    report["files"] = [str(stem.with_suffix(".json")), str(stem.with_suffix(".md"))]
    return report
