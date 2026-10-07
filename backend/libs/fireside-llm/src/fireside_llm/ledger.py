"""账本（02-llm.md §4.6）：每次逻辑调用一条 ``UsageRecord``，各自一条独立短事务；聚合透传仓储。"""

from __future__ import annotations

import logging

from fireside_kernel.events import UsageRecorded
from fireside_kernel.ids import ChannelId, RunId
from fireside_kernel.repositories import TransactionScope

from fireside_llm.ports import LlmRepos
from fireside_llm.types import UsageAggregate, UsageQuery, UsageRecord

logger = logging.getLogger(__name__)


class UsageLedger:
    def __init__(self, repos: LlmRepos, transaction: TransactionScope) -> None:
        self.repos = repos
        self.transaction = transaction

    async def record(self, rec: UsageRecord) -> None:
        """写一条账本记录并发布 ``UsageRecorded``。自己开写事务（模型调用已经结束，不会把调用包进写事务）。"""
        async with self.transaction():
            await self.repos.usage.add(rec)
            self.repos.collect(
                UsageRecorded(
                    cost_usd_micros=rec.cost_usd_micros,
                    modality=rec.modality,
                    world_id=rec.world_id,
                    channel_id=rec.channel_id,
                    branch_id=rec.branch_id,
                    act_id=rec.act_id,
                    run_id=rec.run_id,
                    job_id=rec.job_id,
                )
            )
        logger.info(
            "usage recorded id=%s purpose=%s model=%s outcome=%s in=%d out=%d units=%d cost=%d run=%s act=%s job=%s",
            rec.id,
            rec.purpose,
            rec.model,
            rec.outcome,
            rec.tokens_in,
            rec.tokens_out,
            rec.units,
            rec.cost_usd_micros,
            rec.run_id,
            rec.act_id,
            rec.job_id,
        )

    async def safe_record(self, rec: UsageRecord) -> None:
        """在 finally 中使用：账本写失败只记日志，不掩盖原始异常。"""
        try:
            await self.record(rec)
        except Exception:  # noqa: BLE001
            logger.exception(
                "failed to write usage record %s (purpose=%s outcome=%s)", rec.id, rec.purpose, rec.outcome
            )

    async def aggregate(self, query: UsageQuery | None = None) -> UsageAggregate:
        return await self.repos.usage.aggregate(query or UsageQuery())

    async def sum_by_run(self, run_id: RunId) -> UsageAggregate:
        return await self.repos.usage.aggregate(UsageQuery(run_id=run_id))

    async def recent_by_purpose(self, purpose: str, channel_id: ChannelId | None, limit: int = 20) -> list[UsageRecord]:
        return await self.repos.usage.recent_by_purpose(purpose, channel_id, limit)

    async def list(self, query: UsageQuery | None = None, *, limit: int = 100) -> list[UsageRecord]:
        return await self.repos.usage.list(query or UsageQuery(), limit=limit)


__all__ = ["UsageLedger"]
