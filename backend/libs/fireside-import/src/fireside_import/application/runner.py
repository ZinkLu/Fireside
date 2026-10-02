"""ContinueImport：后台步进循环（11-import.md §3.2 / §4.4 续跑）。

显式拿 ``TransactionScope``：每块"只读取数 → 事务外抽取（模型）→ 独立短写事务"，任何模型调用都不在写事务内。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from typing import Protocol

from fireside_kernel.errors import ValidationError
from fireside_kernel.repositories import TransactionScope

from fireside_import.application.common import get_job, progress
from fireside_import.domain.job import ImportJob
from fireside_import.domain.ports import ImportRepos

logger = logging.getLogger(__name__)


class Steppable(Protocol):
    async def step(self, repos: ImportRepos, transaction: TransactionScope, job_id: str) -> bool: ...


async def continue_import(
    repos: ImportRepos,
    transaction: TransactionScope,
    job_id: str,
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
        if not await importer.step(repos, transaction, job_id):
            break
        n += 1
    job = await get_job(repos, job_id)
    logger.info("continue import ended job=%s status=%s steps=%d", job_id, job.status, n)
    return job


async def resume_import(repos: ImportRepos, job_id: str) -> ImportJob:
    """``POST /imports/{id}/resume``：failed（提供方不可用等）且仍有未处理块 → 回到 parsing；cursor 保留。"""
    job = await get_job(repos, job_id)
    if job.status == "parsing":
        return job
    if job.status != "failed" or job.kind not in ("rulebook", "script"):
        raise ValidationError("这次导入不需要继续", {"status": job.status})
    if await repos.imports.next_pending_chunk(job_id) is None:
        raise ValidationError("没有剩下要处理的内容", {"job_id": job_id})
    job = replace(job, error=None, finished_at=None).to("parsing", repos.clock.now())
    await repos.imports.update_job(job)
    progress(repos, job, "parsing")
    logger.info("import resumed job=%s next_chunk=%d", job_id, job.cursor.next_chunk_index)
    return job


async def jobs_to_resume(repos: ImportRepos) -> list[str]:
    """进程重启：所有 parsing 的 job 重新入队。"""
    ids = [j.id for j in await repos.imports.list_jobs(status="parsing")]
    if ids:
        logger.info("import jobs to resume after restart: %s", ids)
    return ids
