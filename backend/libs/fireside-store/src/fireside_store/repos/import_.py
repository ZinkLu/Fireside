"""import 仓储：imports / import_items / import_chunks（索引列 + data_json）。"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from fireside_import.domain.job import Chunk, ImportItem, ImportJob
from fireside_kernel.clock import iso

from fireside_store.codec import from_jsonable, to_jsonable
from fireside_store.repos.base import SqliteRepo, jdump, jload

logger = logging.getLogger(__name__)


class SqliteImportRepository(SqliteRepo):
    # ------------------------------------------------------------ jobs
    def add_job(self, job: ImportJob) -> None:
        self.exec(
            "INSERT INTO imports(id, kind, status, world_id, data_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            (
                job.id,
                job.kind,
                job.status,
                job.world_id,
                jdump(to_jsonable(job)),
                iso(job.created_at),
                iso(job.updated_at),
            ),
        )
        logger.debug("import job added id=%s kind=%s", job.id, job.kind)

    def get_job(self, job_id: str) -> ImportJob | None:
        r = self.one("SELECT data_json FROM imports WHERE id=?", (job_id,))
        return from_jsonable(ImportJob, jload(r[0])) if r else None

    def update_job(self, job: ImportJob) -> None:
        self.exec(
            "UPDATE imports SET status=?, world_id=?, data_json=?, updated_at=? WHERE id=?",
            (job.status, job.world_id, jdump(to_jsonable(job)), iso(job.updated_at), job.id),
        )
        logger.debug("import job updated id=%s status=%s", job.id, job.status)

    def list_jobs(self, *, status: str | None = None, world_id: str | None = None) -> list[ImportJob]:
        sql, params = "SELECT data_json FROM imports WHERE 1=1", []
        if status:
            sql += " AND status=?"
            params.append(status)
        if world_id:
            sql += " AND world_id=?"
            params.append(world_id)
        rows = self.all(sql + " ORDER BY created_at, id", params)
        return [from_jsonable(ImportJob, jload(r[0])) for r in rows]

    # ------------------------------------------------------------ items
    def add_items(self, items: Sequence[ImportItem]) -> None:
        for it in items:
            self.exec(
                "INSERT INTO import_items(id, job_id, kind, status, dedupe_key, source_id, data_json, created_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (
                    it.id,
                    it.job_id,
                    it.kind,
                    it.status,
                    it.dedupe_key,
                    it.source_id,
                    jdump(to_jsonable(it)),
                    iso(it.created_at),
                ),
            )
        if items:
            logger.debug("import items added job=%s n=%d", items[0].job_id, len(items))

    def get_item(self, item_id: str) -> ImportItem | None:
        r = self.one("SELECT data_json FROM import_items WHERE id=?", (item_id,))
        return from_jsonable(ImportItem, jload(r[0])) if r else None

    def update_item(self, item: ImportItem) -> None:
        self.exec(
            "UPDATE import_items SET status=?, data_json=? WHERE id=?", (item.status, jdump(to_jsonable(item)), item.id)
        )

    def list_items(
        self,
        job_id: str,
        *,
        status: str | None = None,
        kind: str | None = None,
        limit: int = 100,
        after_id: str | None = None,
    ) -> list[ImportItem]:
        sql, params = "SELECT data_json FROM import_items WHERE job_id=?", [job_id]
        if status:
            sql += " AND status=?"
            params.append(status)
        if kind:
            sql += " AND kind=?"
            params.append(kind)
        if after_id:
            sql += " AND id>?"
            params.append(after_id)
        rows = self.all(sql + " ORDER BY id LIMIT ?", [*params, limit])
        return [from_jsonable(ImportItem, jload(r[0])) for r in rows]

    def items_by_dedupe(self, job_id: str, key: str) -> list[ImportItem]:
        rows = self.all("SELECT data_json FROM import_items WHERE job_id=? AND dedupe_key=? ORDER BY id", (job_id, key))
        return [from_jsonable(ImportItem, jload(r[0])) for r in rows]

    def count_items(self, job_id: str) -> dict[str, int]:
        rows = self.all("SELECT status, COUNT(*) FROM import_items WHERE job_id=? GROUP BY status", (job_id,))
        return {r[0]: r[1] for r in rows}

    # ------------------------------------------------------------ chunks
    def upsert_chunks(self, chunks: Sequence[Chunk]) -> None:
        for c in chunks:
            self.exec(
                "INSERT INTO import_chunks(job_id, idx, status, data_json) VALUES (?,?,?,?)"
                " ON CONFLICT(job_id, idx) DO UPDATE SET status=excluded.status, data_json=excluded.data_json",
                (c.job_id, c.index, c.status, jdump(to_jsonable(c))),
            )

    def next_pending_chunk(self, job_id: str) -> Chunk | None:
        r = self.one(
            "SELECT data_json FROM import_chunks WHERE job_id=? AND status='pending' ORDER BY idx LIMIT 1", (job_id,)
        )
        return from_jsonable(Chunk, jload(r[0])) if r else None

    def mark_chunk(self, job_id: str, index: int, status: str, error: str | None = None) -> None:
        r = self.one("SELECT data_json FROM import_chunks WHERE job_id=? AND idx=?", (job_id, index))
        if r is None:
            logger.warning("mark_chunk on missing chunk job=%s idx=%d", job_id, index)
            return
        data = jload(r[0])
        data["status"] = status
        data["error"] = error
        self.exec(
            "UPDATE import_chunks SET status=?, data_json=? WHERE job_id=? AND idx=?",
            (status, jdump(data), job_id, index),
        )

    def chunks(self, job_id: str) -> list[Chunk]:
        rows = self.all("SELECT data_json FROM import_chunks WHERE job_id=? ORDER BY idx", (job_id,))
        return [from_jsonable(Chunk, jload(r[0])) for r in rows]
