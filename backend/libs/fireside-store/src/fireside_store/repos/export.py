"""export 仓储：exports 表（索引列 + data_json）。"""

from __future__ import annotations

import logging

from fireside_export.domain.job import ExportJob
from fireside_kernel.clock import iso

from fireside_store.codec import from_jsonable, to_jsonable
from fireside_store.repos.base import SqliteRepo, jdump, jload

logger = logging.getLogger(__name__)


class SqliteExportJobRepository(SqliteRepo):
    def add(self, job: ExportJob) -> None:
        self.exec(
            "INSERT INTO exports(id, kind, status, data_json, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (job.id, job.kind, job.status, jdump(to_jsonable(job)), iso(job.created_at), iso(job.updated_at)),
        )
        logger.debug("export job added id=%s status=%s", job.id, job.status)

    def get(self, job_id: str) -> ExportJob | None:
        r = self.one("SELECT data_json FROM exports WHERE id=?", (job_id,))
        return from_jsonable(ExportJob, jload(r[0])) if r else None

    def update(self, job: ExportJob) -> None:
        self.exec(
            "UPDATE exports SET status=?, data_json=?, updated_at=? WHERE id=?",
            (job.status, jdump(to_jsonable(job)), iso(job.updated_at), job.id),
        )
        logger.debug("export job updated id=%s status=%s", job.id, job.status)

    def list(self, *, status: str | None = None, limit: int = 100) -> list[ExportJob]:
        if status:
            rows = self.all(
                "SELECT data_json FROM exports WHERE status=? ORDER BY created_at DESC, id DESC LIMIT ?",
                (status, limit),
            )
        else:
            rows = self.all("SELECT data_json FROM exports ORDER BY created_at DESC, id DESC LIMIT ?", (limit,))
        return [from_jsonable(ExportJob, jload(r[0])) for r in rows]
