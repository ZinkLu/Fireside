"""ContinueImport：后台步进循环（11-import.md §3.2 / §4.4 续跑）。

导入器（``Steppable``）自己持有 ``TransactionScope``：每块"只读取数 → 事务外抽取（模型）→ 独立短写事务"，
任何模型调用都不在写事务内。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING, Protocol

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import ImportId

from fireside_import.domain.job import ImportJob
from fireside_import.domain.ports import ImportRepository

if TYPE_CHECKING:
    from fireside_import.application.common import ImportCommonService

logger = logging.getLogger(__name__)


class Steppable(Protocol):
    async def step(self, job_id: ImportId) -> bool: ...


class ImportRunnerService(BaseService):
    """导入的步进、续跑与重启恢复。"""

    clock: Clock
    imports: ImportRepository
    import_common_service: ImportCommonService

    async def continue_import(
        self,
        job_id: ImportId,
        importer: Steppable,
        *,
        max_steps: int | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> ImportJob:
        """循环 ``importer.step`` 直到无块（或达到 ``max_steps`` / 被要求停止——用于测试中途"杀进程"与取消）。"""
        n = 0
        logger.info("continue import job=%s importer=%s", job_id, type(importer).__name__)
        while True:
            if max_steps is not None and n >= max_steps:
                logger.info("continue import paused job=%s after %d step(s)", job_id, n)
                break
            if should_stop is not None and should_stop():
                logger.info("continue import stopped on request job=%s", job_id)
                break
            if not await importer.step(job_id):
                break
            n += 1
        job = await self.import_common_service.get_job(job_id)
        logger.info("continue import ended job=%s status=%s steps=%d", job_id, job.status, n)
        return job

    async def resume_import(self, job_id: ImportId) -> ImportJob:
        """``POST /imports/{id}/resume``：重试提供方中断或输出无效的块；已完成块与已采纳内容保留。"""
        job = await self.import_common_service.get_job(job_id)
        if job.status == "parsing":
            return job
        retryable = job.status == "failed" or (job.status in ("proposed", "done") and job.stats.chunks_failed > 0)
        if not retryable or job.kind not in ("rulebook", "script"):
            raise ValidationError("这次导入不需要继续", {"status": job.status})
        failed_chunks = [chunk for chunk in await self.imports.chunks(job_id) if chunk.status == "failed"]
        for chunk in failed_chunks:
            await self.imports.mark_chunk(job_id, chunk.index, "pending")
        if failed_chunks:
            job = job.with_stats(self.clock.now(), chunks_failed=-len(failed_chunks))
            job = replace(job, cursor=replace(job.cursor, next_chunk_index=min(chunk.index for chunk in failed_chunks)))
        if await self.imports.next_pending_chunk(job_id) is None:
            raise ValidationError("没有剩下要处理的内容", {"job_id": job_id})
        job = replace(job, error=None, finished_at=None).to("parsing", self.clock.now())
        await self.imports.update_job(job)
        self.import_common_service.progress(job, "parsing")
        logger.info("import resumed job=%s next_chunk=%d", job_id, job.cursor.next_chunk_index)
        return job

    async def jobs_to_resume(self) -> list[ImportId]:
        """进程重启：所有 parsing 的 job 重新入队。"""
        ids = [j.id for j in await self.imports.list_jobs(status="parsing")]
        if ids:
            logger.info("import jobs to resume after restart: %s", ids)
        return ids
