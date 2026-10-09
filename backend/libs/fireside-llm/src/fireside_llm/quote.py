"""报价（02-llm.md §4.7）：零模型调用；历史 ≥ 5 条用滑动平均，否则用缺省表。"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import replace
from typing import Final

from fireside_kernel.ids import ChannelId
from fireside_kernel.money import cost_from_tokens

from fireside_llm.ledger import UsageLedger
from fireside_llm.purposes import Purpose, as_purpose
from fireside_llm.routing import Router
from fireside_llm.types import CallContext, Quote, QuoteLine, QuotePlan, UsageRecord

logger = logging.getLogger(__name__)

HISTORY_LIMIT = 20
HISTORY_MIN = 5

# (平均输入 token, 平均输出 token)：保守值，由 bench 校准
DEFAULTS: Final[Mapping[Purpose, tuple[int, int]]] = {
    Purpose.actor_turn: (4000, 300),
    Purpose.director_instruct: (4000, 300),
    Purpose.narrator: (3000, 400),
    Purpose.summary: (8000, 800),
    Purpose.distill: (3000, 300),
    Purpose.monologue: (3000, 300),
    Purpose.inner_monologue: (3000, 200),
    Purpose.classify_action: (1500, 50),
    Purpose.classify_ooc: (1500, 50),
    Purpose.conflict_semantic: (1500, 100),
    Purpose.direction_suggest: (4000, 400),
    Purpose.driver_autopilot: (3000, 200),
    Purpose.render_prose: (6000, 1500),
    Purpose.fold_rewrite: (1500, 200),
    Purpose.embed: (500, 0),
    Purpose.rulebook_extract: (8000, 2000),
    Purpose.script_import: (8000, 2000),
    Purpose.script_split: (8000, 1000),
    Purpose.script_extract: (8000, 2000),
    Purpose.media_prompt: (800, 200),
    Purpose.continuity_extract: (6000, 2000),
    Purpose.continuity_judge: (6000, 800),
}
FALLBACK_DEFAULT = (3000, 300)


def _avg(records: list[UsageRecord]) -> tuple[int, int]:
    n = len(records)
    return (round(sum(r.tokens_in for r in records) / n), round(sum(r.tokens_out for r in records) / n))


class QuoteEstimator:
    def __init__(self, router: Router, ledger: UsageLedger) -> None:
        self.router = router
        self.ledger = ledger

    async def _history(self, purpose: Purpose, channel_id: ChannelId | None) -> list[UsageRecord]:
        def usable(recs: list[UsageRecord]) -> list[UsageRecord]:
            return [r for r in recs if r.outcome != "failed"][:HISTORY_LIMIT]

        hist: list[UsageRecord] = []
        if channel_id is not None:
            hist = usable(await self.ledger.recent_by_purpose(purpose.value, channel_id, HISTORY_LIMIT))
        if len(hist) < HISTORY_MIN:
            hist = usable(await self.ledger.recent_by_purpose(purpose.value, None, HISTORY_LIMIT))
        return hist

    async def quote(self, plan: QuotePlan, ctx: CallContext) -> Quote:
        basis = "history"
        lines: list[QuoteLine] = []
        for item in plan.items:
            purpose = as_purpose(item.purpose)
            item_ctx = replace(
                ctx, is_key_act=item.is_key_act or ctx.is_key_act, model_override=item.model or ctx.model_override
            )
            spec = self.router.resolve(purpose, item_ctx)
            hist = await self._history(purpose, ctx.channel_id)
            if len(hist) >= HISTORY_MIN:
                avg_in, avg_out = _avg(hist)
            else:
                avg_in, avg_out = DEFAULTS.get(purpose, FALLBACK_DEFAULT)
                basis = "default"
            # 调用方的估算（如 hydration 只算记忆部分）不含系统提示、工具循环与本幕已发生的事，
            # 只能抬高、不能压低历史 / 缺省均值
            est_in = max(item.est_tokens_in or 0, avg_in)
            per_call = cost_from_tokens(est_in, spec.price_in) + cost_from_tokens(avg_out, spec.price_out)
            lines.append(
                QuoteLine(
                    purpose=purpose,
                    model=spec.id,
                    count=item.count,
                    est_tokens_in=est_in,
                    est_tokens_out=avg_out,
                    est_usd_micros=item.count * per_call,
                    cost_unknown=item.count > 0 and not spec.price_known,
                )
            )
        factor = max(1, plan.parallel_factor)
        total = sum(line.est_usd_micros for line in lines) * factor
        quote = Quote(
            calls=tuple(lines),
            total_usd_micros=total,
            basis=basis if lines else "default",
            parallel_factor=factor,
            cost_unknown=any(line.cost_unknown for line in lines),
        )
        logger.info(
            "quote: %d line(s) total=%d basis=%s parallel=%d channel=%s",
            len(lines),
            total,
            quote.basis,
            factor,
            ctx.channel_id,
        )
        return quote
