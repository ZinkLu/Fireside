"""Persist model usage in a separate short transaction."""

from __future__ import annotations

import builtins
import logging

from fireside_kernel.repositories import TransactionScope

from fireside.store.repositories import SqlRepositories
from fireside_models.events import UsageRecorded
from fireside_models.ids import GameId
from fireside_models.llm import UsageAggregate, UsageQuery, UsageRecord

logger = logging.getLogger(__name__)


class UsageLedger:
    def __init__(self, repos: SqlRepositories, transaction: TransactionScope) -> None:
        self.repos = repos
        self.transaction = transaction

    async def record(self, rec: UsageRecord) -> None:
        """Write a usage record."""
        async with self.transaction():
            await self.repos.usage.add(rec)
            self.repos.collect(
                UsageRecorded(
                    cost_usd_micros=rec.cost_usd_micros,
                    world_id=rec.world_id,
                    game_id=rec.game_id,
                    job_id=rec.job_id,
                )
            )
        logger.info(
            "usage recorded id=%s purpose=%s model=%s outcome=%s in=%d out=%d cache=%d cost=%d game=%s job=%s",
            rec.id,
            rec.purpose,
            rec.model,
            rec.outcome,
            rec.tokens_in,
            rec.tokens_out,
            rec.tokens_cache_read,
            rec.cost_usd_micros,
            rec.game_id,
            rec.job_id,
        )

    async def safe_record(self, rec: UsageRecord) -> None:
        """Log persistence failures during accounting."""
        try:
            await self.record(rec)
        except Exception:  # noqa: BLE001
            logger.exception(
                "failed to write usage record %s (purpose=%s outcome=%s)", rec.id, rec.purpose, rec.outcome
            )

    async def aggregate(self, query: UsageQuery | None = None) -> UsageAggregate:
        return await self.repos.usage.aggregate(query or UsageQuery())

    async def recent_by_purpose(
        self, purpose: str, game_id: GameId | None, limit: int = 20
    ) -> builtins.list[UsageRecord]:
        return await self.repos.usage.recent_by_purpose(purpose, game_id, limit)

    async def list(self, query: UsageQuery | None = None, *, limit: int = 100) -> builtins.list[UsageRecord]:
        return await self.repos.usage.list(query or UsageQuery(), limit=limit)


__all__ = ["UsageLedger"]
