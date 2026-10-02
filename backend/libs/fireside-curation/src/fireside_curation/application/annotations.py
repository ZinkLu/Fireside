"""作者批注（线头 / 备注）的增改查（08-curation.md §3.2）。元数据：不进 hydration、不进模组（INV-4）。"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import new_annotation_id
from fireside_timeline.application import service as tl

from fireside_curation.application._common import get_annotation
from fireside_curation.domain.annotation import Annotation, AnnotationRefs

logger = logging.getLogger(__name__)

_KINDS = ("thread", "note")
_STATUSES = ("open", "resolved")


def create_annotation(uow: Any, act_id: str, *, kind: str, text: str, refs: AnnotationRefs | None = None) -> Annotation:
    act = tl.get_act(uow, act_id)
    if kind not in _KINDS:
        raise ValidationError("未知的批注类型", {"kind": kind})
    if not text.strip():
        raise ValidationError("批注内容不能为空")
    now = uow.clock.now()
    r = refs or AnnotationRefs()
    a = Annotation(
        id=new_annotation_id(),
        channel_id=act.channel_id,
        act_id=act.id,
        kind=kind,  # type: ignore[arg-type]
        text=text.strip(),
        refs=AnnotationRefs(event_ids=tuple(dict.fromkeys(r.event_ids)), fact_ids=tuple(dict.fromkeys(r.fact_ids))),
        created_at=now,
        updated_at=now,
    )
    uow.annotations.add(a)
    logger.info("annotation created id=%s act=%s kind=%s", a.id, act.id, kind)
    return a


def update_annotation(
    uow: Any,
    annotation_id: str,
    *,
    text: str | None = None,
    status: str | None = None,
    resolved_act_id: str | None = None,
) -> Annotation:
    a = get_annotation(uow, annotation_id)
    if text is not None:
        if not text.strip():
            raise ValidationError("批注内容不能为空")
        a = replace(a, text=text.strip())
    if status is not None:
        if status not in _STATUSES:
            raise ValidationError("未知的批注状态", {"status": status})
        a = replace(a, status=status, resolved_act_id=None if status == "open" else a.resolved_act_id)  # type: ignore[arg-type]
    if resolved_act_id is not None:
        r = tl.get_act(uow, resolved_act_id)
        if r.channel_id != a.channel_id:
            raise ValidationError("收线的那一幕不在这部剧本里", {"act_id": resolved_act_id})
        a = replace(a, resolved_act_id=r.id, status="resolved")
    a = replace(a, updated_at=uow.clock.now())
    uow.annotations.save(a)
    logger.info("annotation updated id=%s status=%s resolved_act=%s", a.id, a.status, a.resolved_act_id)
    return a


def list_annotations(
    uow: Any,
    channel_id: str,
    *,
    status: str | None = None,
    kind: str | None = None,
    act_ids: Sequence[str] | None = None,
) -> list[Annotation]:
    items = list(
        uow.annotations.for_acts(channel_id, act_ids)
        if act_ids is not None
        else uow.annotations.list_for_channel(channel_id, status)
    )
    if act_ids is not None and status is not None:
        items = [a for a in items if a.status == status]
    if kind is not None:
        items = [a for a in items if a.kind == kind]
    return items
