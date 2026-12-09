"""Estimate model costs before a run."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Final

from fireside_kernel.money import cost_from_tokens

from fireside.llm.ledger import UsageLedger
from fireside.llm.purposes import as_purpose
from fireside.llm.routing import Router
from fireside.models.ids import GameId
from fireside.models.llm import CallContext, Purpose, Quote, QuoteLine, QuotePlan, UsageRecord

logger = logging.getLogger(__name__)

HISTORY_LIMIT = 20
HISTORY_MIN = 5

# Conservative mean input and output token counts by purpose.
DEFAULTS: Final[Mapping[Purpose, tuple[int, int]]] = {
    Purpose.gm_turn: (8000, 500),
    # A voice fork resends the GM's whole prefix and writes one short line.
    Purpose.gm_voice: (8000, 150),
    Purpose.seat_turn: (4000, 300),
    Purpose.summary_draft: (2000, 150),
    Purpose.channel_judge: (800, 60),
    # A session compacts at 70% of its context window by default, most of which the summary request carries.
    Purpose.compact: (60000, 1500),
}
FALLBACK_DEFAULT = (3000, 300)


def _avg(records: list[UsageRecord]) -> tuple[int, int]:
    n = len(records)
    return (round(sum(r.tokens_in for r in records) / n), round(sum(r.tokens_out for r in records) / n))


class QuoteEstimator:
    def __init__(self, router: Router, ledger: UsageLedger) -> None:
        self.router = router
        self.ledger = ledger

    async def _history(self, purpose: Purpose, game_id: GameId | None) -> list[UsageRecord]:
        def usable(recs: list[UsageRecord]) -> list[UsageRecord]:
            return [r for r in recs if r.outcome != "failed"][:HISTORY_LIMIT]

        hist: list[UsageRecord] = []
        if game_id is not None:
            hist = usable(await self.ledger.recent_by_purpose(purpose.value, game_id, HISTORY_LIMIT))
        if len(hist) < HISTORY_MIN:
            hist = usable(await self.ledger.recent_by_purpose(purpose.value, None, HISTORY_LIMIT))
        return hist

    async def quote(self, plan: QuotePlan, ctx: CallContext) -> Quote:
        basis = "history"
        lines: list[QuoteLine] = []
        for item in plan.items:
            purpose = as_purpose(item.purpose)
            item_ctx = ctx.model_copy(update={"model_override": item.model or ctx.model_override})
            spec = self.router.resolve(purpose, item_ctx)
            hist = await self._history(purpose, ctx.game_id)
            if len(hist) >= HISTORY_MIN:
                avg_in, avg_out = _avg(hist)
            else:
                avg_in, avg_out = DEFAULTS.get(purpose, FALLBACK_DEFAULT)
                basis = "default"
            # Caller estimates exclude instructions and tool exchanges, so they can only raise the budget.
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
            "quote: %d line(s) total=%d basis=%s parallel=%d game=%s",
            len(lines),
            total,
            quote.basis,
            factor,
            ctx.game_id,
        )
        return quote
