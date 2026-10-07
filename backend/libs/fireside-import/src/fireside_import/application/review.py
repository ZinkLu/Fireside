"""审阅：AcceptItems / RejectItems / GetImport / resume（11-import.md §4.5）。零模型调用。

接受：实体先于设定落库；``structured_by_name`` 与知晓者名字在接受时解析（失败 → structured=None，不丢弃）；
显式接受 ``conflicted`` 项 = "新值作数"：写新设定 + 对既有设定写全局 ``revision`` 终止（note=import）。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import EntityId, ImportId, ImportItemId
from fireside_kernel.paging import decode_cursor, encode_cursor
from fireside_world.domain.ports import EntityRepository

from fireside_import.application.common import NameIndex, resolve_by_name
from fireside_import.domain.job import ImportItem, ImportJob, ImportStatus, ItemCounts, ItemKind, ItemReason, ItemStatus
from fireside_import.domain.ports import ImportRepository

if TYPE_CHECKING:
    from fireside_world.application.facts import FactService

    from fireside_import.application.common import ImportCommonService

logger = logging.getLogger(__name__)

PAGE_MAX = 500


@dataclass(frozen=True, kw_only=True)
class ImportView:
    job: ImportJob
    items: list[ImportItem] = field(default_factory=list)
    next_cursor: str | None = None
    counts: ItemCounts = field(default_factory=ItemCounts)


class ImportReviewService(BaseService):
    """审阅导入项：查看、接受、拒绝。"""

    clock: Clock
    entities: EntityRepository
    imports: ImportRepository
    import_common_service: ImportCommonService
    fact_service: FactService

    async def get_import(
        self,
        job_id: ImportId,
        *,
        status: ItemStatus | None = None,
        kind: ItemKind | None = None,
        limit: int = 100,
        cursor: str | None = None,
    ) -> ImportView:
        job = await self.import_common_service.get_job(job_id)
        limit = max(1, min(limit, PAGE_MAX))
        after_raw = decode_cursor(cursor, "itm")
        after = ImportItemId(after_raw) if after_raw is not None else None
        rows = list(await self.imports.list_items(job_id, status=status, kind=kind, limit=limit + 1, after_id=after))
        nxt = encode_cursor(rows[limit - 1].id) if len(rows) > limit else None
        counts = await self.imports.count_items(job_id)
        logger.debug("get import job=%s status=%s kind=%s rows=%d", job_id, status, kind, min(len(rows), limit))
        return ImportView(job=job, items=rows[:limit], next_cursor=nxt, counts=counts)

    async def _selected(
        self, job: ImportJob, item_ids: Sequence[ImportItemId] | None, statuses: tuple[ItemStatus, ...]
    ) -> list[ImportItem]:
        if item_ids is None:
            out: list[ImportItem] = []
            for st in statuses:
                after: ImportItemId | None = None
                while True:
                    page = list(await self.imports.list_items(job.id, status=st, limit=PAGE_MAX, after_id=after))
                    out.extend(page)
                    if len(page) < PAGE_MAX:
                        break
                    after = page[-1].id
            return sorted(out, key=lambda i: i.id)
        out = []
        for iid in item_ids:
            it = await self.imports.get_item(iid)
            if it is None or it.job_id != job.id:
                raise ValidationError("审阅项不属于这次导入", {"item_id": iid})
            if it.status in statuses:
                out.append(it)
        return out

    async def _finish(self, job: ImportJob) -> ImportJob:
        counts = await self.imports.count_items(job.id)
        status: ImportStatus
        if job.status == "parsing":
            status = "parsing"
        elif counts.open == 0:
            status = "done"
        else:
            status = "proposed"
        stats = replace(
            job.stats,
            items_proposed=counts.proposed,
            items_accepted=counts.accepted,
            items_rejected=counts.rejected,
            items_conflicted=counts.conflicted,
        )
        job = replace(job, stats=stats).to(status, self.clock.now())
        await self.imports.update_job(job)
        return job

    async def accept_items(self, job_id: ImportId, item_ids: Sequence[ImportItemId] | None = None) -> ImportJob:
        """``item_ids=None`` → 全部 proposed + conflicted。"""
        job = await self.import_common_service.get_job(job_id)
        if job.status not in ("proposed", "done", "parsing"):
            raise ValidationError("这次导入现在不能接受条目", {"status": job.status})
        world_id = job.world_id
        if not world_id:
            raise ValidationError("这次导入没有目标世界")
        prev = job.status
        job = job.to("accepting", self.clock.now())
        items = await self._selected(job, item_ids, ("proposed", "conflicted"))
        logger.info("accept items job=%s selected=%d", job.id, len(items))
        names = NameIndex(await self.entities.list(world_id))
        n_ent = n_fact = 0
        for it in items:
            if it.kind != "entity" or it.entity is None:
                continue
            existing = names.match(it.entity.kind, it.entity.name, it.entity.aliases)
            if existing:
                await self.imports.update_item(replace(it, status="rejected", reason="duplicate", created_ref=existing))
                continue
            e = await self.import_common_service.create_entity_from(world_id, it.entity)
            names.add(e.id, e.kind, e.name, e.aliases)
            await self.imports.update_item(replace(it, status="accepted", created_ref=e.id))
            n_ent += 1
        for it in items:
            p = it.fact
            if it.kind != "fact" or p is None:
                continue
            structured = p.structured or resolve_by_name(p, names)
            known = list(p.known_by) + [EntityId(x) for x in (names.resolve(n) for n in p.known_by_names) if x]
            f = await self.import_common_service.write_fact(job, world_id, p, structured=structured, known_by=known)
            if it.status == "conflicted" and it.conflict is not None:
                await self.fact_service.terminate_fact(
                    it.conflict.existing_fact_id,
                    act_id=None,
                    cause="revision",
                    cause_ref=f.id,
                    note="import",
                )
                logger.info(
                    "conflict resolved by import job=%s new=%s old=%s", job.id, f.id, it.conflict.existing_fact_id
                )
            await self.imports.update_item(replace(it, status="accepted", created_ref=f.id))
            n_fact += 1
        job = replace(job, status=prev)
        job = job.with_stats(self.clock.now(), entities_created=n_ent, facts_created=n_fact)
        job = await self._finish(job)
        logger.info("accept done job=%s entities=%d facts=%d status=%s", job.id, n_ent, n_fact, job.status)
        return job

    async def reject_items(self, job_id: ImportId, item_ids: Sequence[ImportItemId] | None = None) -> ImportJob:
        job = await self.import_common_service.get_job(job_id)
        items = await self._selected(job, item_ids, ("proposed", "conflicted"))
        for it in items:
            reason: ItemReason = "conflict_kept_existing" if it.status == "conflicted" else "user"
            await self.imports.update_item(replace(it, status="rejected", reason=reason))
        job = await self._finish(job)
        logger.info("reject items job=%s n=%d status=%s", job.id, len(items), job.status)
        return job
