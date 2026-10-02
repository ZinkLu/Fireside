"""审阅：AcceptItems / RejectItems / GetImport / resume（11-import.md §4.5）。零模型调用。

接受：实体先于设定落库；``structured_by_name`` 与知晓者名字在接受时解析（失败 → structured=None，不丢弃）；
显式接受 ``conflicted`` 项 = "新值作数"：写新设定 + 对既有设定写全局 ``revision`` 终止（note=import）。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from fireside_kernel.errors import ValidationError
from fireside_kernel.paging import decode_cursor, encode_cursor
from fireside_world.application import facts as fact_app

from fireside_import.application.common import NameIndex, create_entity_from, get_job, resolve_by_name, write_fact
from fireside_import.domain.job import ImportItem, ImportJob

logger = logging.getLogger(__name__)

PAGE_MAX = 500


@dataclass(frozen=True, kw_only=True)
class ImportView:
    job: ImportJob
    items: list[ImportItem] = field(default_factory=list)
    next_cursor: str | None = None
    counts: dict[str, int] = field(default_factory=dict)


def get_import(
    uow: Any,
    job_id: str,
    *,
    status: str | None = None,
    kind: str | None = None,
    limit: int = 100,
    cursor: str | None = None,
) -> ImportView:
    job = get_job(uow, job_id)
    limit = max(1, min(limit, PAGE_MAX))
    after = decode_cursor(cursor, "itm")
    rows = list(uow.imports.list_items(job_id, status=status, kind=kind, limit=limit + 1, after_id=after))
    nxt = encode_cursor(rows[limit - 1].id) if len(rows) > limit else None
    return ImportView(job=job, items=rows[:limit], next_cursor=nxt, counts=dict(uow.imports.count_items(job_id)))


def _selected(uow: Any, job: ImportJob, item_ids: Sequence[str] | None, statuses: tuple[str, ...]) -> list[ImportItem]:
    if item_ids is None:
        out: list[ImportItem] = []
        for st in statuses:
            after = None
            while True:
                page = list(uow.imports.list_items(job.id, status=st, limit=PAGE_MAX, after_id=after))
                out.extend(page)
                if len(page) < PAGE_MAX:
                    break
                after = page[-1].id
        return sorted(out, key=lambda i: i.id)
    out = []
    for iid in item_ids:
        it = uow.imports.get_item(iid)
        if it is None or it.job_id != job.id:
            raise ValidationError("审阅项不属于这次导入", {"item_id": iid})
        if it.status in statuses:
            out.append(it)
    return out


def _finish(uow: Any, job: ImportJob) -> ImportJob:
    counts = uow.imports.count_items(job.id)
    open_ = counts.get("proposed", 0) + counts.get("conflicted", 0)
    status = (
        "done" if open_ == 0 and job.status != "parsing" else ("parsing" if job.status == "parsing" else "proposed")
    )
    stats = replace(
        job.stats,
        items_proposed=counts.get("proposed", 0),
        items_accepted=counts.get("accepted", 0),
        items_rejected=counts.get("rejected", 0),
        items_conflicted=counts.get("conflicted", 0),
    )
    job = replace(job, stats=stats).to(status, uow.clock.now())  # type: ignore[arg-type]
    uow.imports.update_job(job)
    return job


def accept_items(uow: Any, job_id: str, item_ids: Sequence[str] | None = None) -> ImportJob:
    """``item_ids=None`` → 全部 proposed + conflicted。"""
    job = get_job(uow, job_id)
    if job.status not in ("proposed", "done", "parsing"):
        raise ValidationError("这次导入现在不能接受条目", {"status": job.status})
    if not job.world_id:
        raise ValidationError("这次导入没有目标世界")
    prev = job.status
    job = job.to("accepting", uow.clock.now())
    items = _selected(uow, job, item_ids, ("proposed", "conflicted"))
    logger.info("accept items job=%s selected=%d", job.id, len(items))
    names = NameIndex(uow.entities.list(job.world_id))
    n_ent = n_fact = 0
    for it in (i for i in items if i.kind == "entity"):
        assert it.entity is not None
        existing = names.match(it.entity.kind, it.entity.name, it.entity.aliases)
        if existing:
            uow.imports.update_item(replace(it, status="rejected", reason="duplicate", created_ref=existing))
            continue
        e = create_entity_from(uow, job.world_id, it.entity)
        names.add(e.id, e.kind, e.name, e.aliases)
        uow.imports.update_item(replace(it, status="accepted", created_ref=e.id))
        n_ent += 1
    for it in (i for i in items if i.kind == "fact"):
        p = it.fact
        assert p is not None
        structured = p.structured or resolve_by_name(p, names)
        known = list(p.known_by) + [x for x in (names.resolve(n) for n in p.known_by_names) if x]
        f = write_fact(uow, job, job.world_id, p, structured=structured, known_by=known)
        if it.status == "conflicted" and it.conflict is not None:
            fact_app.terminate_fact(
                uow, it.conflict.existing_fact_id, act_id=None, cause="revision", cause_ref=f.id, note="import"
            )
            logger.info("conflict resolved by import job=%s new=%s old=%s", job.id, f.id, it.conflict.existing_fact_id)
        uow.imports.update_item(replace(it, status="accepted", created_ref=f.id))
        n_fact += 1
    job = replace(job, status=prev)
    job = job.with_stats(uow.clock.now(), entities_created=n_ent, facts_created=n_fact)
    job = _finish(uow, job)
    logger.info("accept done job=%s entities=%d facts=%d status=%s", job.id, n_ent, n_fact, job.status)
    return job


def reject_items(uow: Any, job_id: str, item_ids: Sequence[str] | None = None) -> ImportJob:
    job = get_job(uow, job_id)
    items = _selected(uow, job, item_ids, ("proposed", "conflicted"))
    for it in items:
        reason = "conflict_kept_existing" if it.status == "conflicted" else "user"
        uow.imports.update_item(replace(it, status="rejected", reason=reason))
    job = _finish(uow, job)
    logger.info("reject items job=%s n=%d status=%s", job.id, len(items), job.status)
    return job
