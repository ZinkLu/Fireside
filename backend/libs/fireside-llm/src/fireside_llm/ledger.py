"""账本（02-llm.md §4.6）：每次调用一条 ``UsageRecord``，各自一条独立短事务；聚合透传仓储。"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from fireside_kernel.events import UsageRecorded

from fireside_llm.types import UsageAggregate, UsageRecord

logger = logging.getLogger(__name__)

UowFactory = Callable[..., Any]

_FILTER_KEYS = frozenset(
    {
        "channel_id",
        "branch_id",
        "act_id",
        "run_id",
        "world_id",
        "job_id",
        "modality",
        "purpose",
        "since",
        "until",
        "outcome",
    }
)


class UsageLedger:
    def __init__(self, uow_factory: UowFactory) -> None:
        self.uow_factory = uow_factory

    def record(self, rec: UsageRecord) -> None:
        """写一条账本记录并发布 ``UsageRecorded``。自己开写事务；绝不在调用方的写 UoW 内执行。"""
        with self.uow_factory() as u:
            u.usage.add(rec)
            u.collect(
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
            u.commit()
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

    def safe_record(self, rec: UsageRecord) -> None:
        """在 finally 中使用：账本写失败只记日志，不掩盖原始异常。"""
        try:
            self.record(rec)
        except Exception:  # noqa: BLE001
            logger.exception(
                "failed to write usage record %s (purpose=%s outcome=%s)", rec.id, rec.purpose, rec.outcome
            )

    @staticmethod
    def _filters(filters: dict[str, Any]) -> dict[str, Any]:
        unknown = set(filters) - _FILTER_KEYS
        if unknown:
            raise ValueError(f"unknown usage filter(s): {sorted(unknown)}")
        return {k: v for k, v in filters.items() if v is not None}

    def aggregate(self, **filters: Any) -> UsageAggregate:
        with self.uow_factory(readonly=True) as u:
            return u.usage.aggregate(**self._filters(filters))

    def sum_by_run(self, run_id: str) -> UsageAggregate:
        with self.uow_factory(readonly=True) as u:
            return u.usage.sum_by_run(run_id)

    def recent_by_purpose(self, purpose: str, channel_id: str | None, limit: int = 20) -> list[UsageRecord]:
        with self.uow_factory(readonly=True) as u:
            return u.usage.recent_by_purpose(str(purpose), channel_id, limit)

    def list(self, *, limit: int = 100, **filters: Any) -> list[UsageRecord]:
        with self.uow_factory(readonly=True) as u:
            return u.usage.list(limit=limit, **self._filters(filters))
