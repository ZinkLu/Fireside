"""作者批注（线头 / 备注）的增改查（08-curation.md §3.2）。元数据：不进 hydration、不进模组（INV-4）。"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace
from typing import Final, TypeGuard

from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import new_annotation_id
from fireside_timeline.application import service as tl

from fireside_curation.application._common import get_annotation
from fireside_curation.domain.annotation import Annotation, AnnotationKind, AnnotationRefs, AnnotationStatus
from fireside_curation.domain.ports import CurationRepos

logger = logging.getLogger(__name__)

_KINDS: Final[tuple[AnnotationKind, ...]] = ("thread", "note")
_STATUSES: Final[tuple[AnnotationStatus, ...]] = ("open", "resolved")


def _is_kind(v: str) -> TypeGuard[AnnotationKind]:
    return v in _KINDS


def _is_status(v: str) -> TypeGuard[AnnotationStatus]:
    return v in _STATUSES


async def create_annotation(
    repos: CurationRepos, act_id: str, *, kind: str, text: str, refs: AnnotationRefs | None = None
) -> Annotation:
    act = await tl.get_act(repos, act_id)
    if not _is_kind(kind):
        raise ValidationError("未知的批注类型", {"kind": kind})
    if not text.strip():
        raise ValidationError("批注内容不能为空")
    now = repos.clock.now()
    r = refs or AnnotationRefs()
    a = Annotation(
        id=new_annotation_id(),
        channel_id=act.channel_id,
        act_id=act.id,
        kind=kind,
        text=text.strip(),
        refs=AnnotationRefs(event_ids=tuple(dict.fromkeys(r.event_ids)), fact_ids=tuple(dict.fromkeys(r.fact_ids))),
        created_at=now,
        updated_at=now,
    )
    await repos.annotations.add(a)
    logger.info("annotation created id=%s act=%s kind=%s", a.id, act.id, kind)
    return a


async def update_annotation(
    repos: CurationRepos,
    annotation_id: str,
    *,
    text: str | None = None,
    status: str | None = None,
    resolved_act_id: str | None = None,
) -> Annotation:
    a = await get_annotation(repos, annotation_id)
    logger.info("update annotation id=%s status=%s resolved_act=%s", annotation_id, status, resolved_act_id)
    if text is not None:
        if not text.strip():
            raise ValidationError("批注内容不能为空")
        a = replace(a, text=text.strip())
    if status is not None:
        if not _is_status(status):
            raise ValidationError("未知的批注状态", {"status": status})
        a = replace(a, status=status, resolved_act_id=None if status == "open" else a.resolved_act_id)
    if resolved_act_id is not None:
        r = await tl.get_act(repos, resolved_act_id)
        if r.channel_id != a.channel_id:
            raise ValidationError("收线的那一幕不在这部剧本里", {"act_id": resolved_act_id})
        a = replace(a, resolved_act_id=r.id, status="resolved")
    a = replace(a, updated_at=repos.clock.now())
    await repos.annotations.save(a)
    logger.info("annotation updated id=%s status=%s resolved_act=%s", a.id, a.status, a.resolved_act_id)
    return a


async def list_annotations(
    repos: CurationRepos,
    channel_id: str,
    *,
    status: str | None = None,
    kind: str | None = None,
    act_ids: Sequence[str] | None = None,
) -> list[Annotation]:
    st: AnnotationStatus | None = None
    if status is not None:
        if not _is_status(status):
            logger.debug("list annotations: unknown status %r → empty", status)
            return []
        st = status
    if act_ids is not None:
        items = list(await repos.annotations.for_acts(channel_id, act_ids))
        if st is not None:
            items = [a for a in items if a.status == st]
    else:
        items = list(await repos.annotations.list_for_channel(channel_id, st))
    if kind is not None:
        items = [a for a in items if a.kind == kind]
    logger.debug("list annotations channel=%s status=%s kind=%s → %d", channel_id, status, kind, len(items))
    return items
