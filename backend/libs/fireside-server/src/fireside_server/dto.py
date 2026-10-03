"""实体 → 契约形状（30-contracts/01-rest-api.md）。角色视图按 RedactionPlan 裁剪（13-access.md §4.2）。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from fireside_store.codec import to_jsonable

if TYPE_CHECKING:
    from fireside_channel import Event, Seat
    from fireside_rehearsal import Run
    from fireside_rehearsal.application import ActDetail
    from fireside_world import Entity, Fact

    from fireside_server.tasks import TaskHandle

logger = logging.getLogger(__name__)


def j(obj: object) -> Any:  # noqa: ANN401 - JSON 值：dict / list / 标量随入参而定，调用方按所传实体就地取用或下标改写
    """领域 dataclass / 列表 → JSON 值。"""
    if obj is None:
        return None
    if isinstance(obj, (list, tuple)):
        return [j(x) for x in obj]
    if isinstance(obj, dict):
        return {k: j(v) for k, v in obj.items()}
    if isinstance(obj, (str, int, float, bool)):
        return obj
    return to_jsonable(obj)


def event_dto(e: Event) -> dict[str, Any]:
    d = j(e)
    d["author"] = {"seat_id": e.author.seat_id} if e.author.kind == "seat" else {"role": e.author.kind}
    d["text"] = e.content.text
    d["structured"] = j(e.content.structured)
    d["sub_channel"] = {"id": e.sub_channel_id, "kind": e.sub_channel_kind} if e.sub_channel_id else None
    return d


def seat_dto(seat: Seat, entity: Entity | None = None, *, restricted: bool = False) -> dict[str, Any]:
    d: dict[str, Any] = {
        "id": seat.id,
        "channel_id": seat.channel_id,
        "role": seat.role,
        "entity_id": seat.entity_id,
        "sort_order": seat.sort_order,
        "occupant": {"kind": seat.occupant.kind} if restricted else j(seat.occupant),
    }
    if entity is not None:
        d["entity"] = {"id": entity.id, "name": entity.name, "summary": entity.summary, "avatar_ref": entity.avatar_ref}
    return d


def entity_dto(e: Entity, *, view_entity: str | None = None, is_author: bool = True) -> dict[str, Any]:
    d = j(e)
    if not is_author:
        if e.id == view_entity and e.profile:
            d["profile"] = {k: d["profile"][k] for k in ("persona", "voice", "motivation", "initial_beliefs")}
        else:
            d = {k: d[k] for k in ("id", "world_id", "kind", "name", "aliases", "summary", "avatar_ref", "status")}
    return d


def fact_dto(
    f: Fact,
    *,
    effective: bool | None = None,
    terminated_at_act: str | None = None,
    born_depth: int | None = None,
    is_author: bool = True,
) -> dict[str, Any]:
    d = j(f)
    if effective is not None:
        d["effective"] = effective
    d["terminated_at_act"] = terminated_at_act
    d["born_depth"] = born_depth
    if not is_author:
        d.pop("presentation", None)
        d.pop("provenance", None)
        d["knowledge"] = {"scope": f.knowledge.scope}
    return d


def run_dto(r: Run, *, is_author: bool = True) -> dict[str, Any]:
    d = j(r)
    if not is_author:
        d.pop("plan", None)
        d.pop("usage", None)
    return d


def act_detail_dto(detail: ActDetail, *, is_author: bool = True, quote: object = None) -> dict[str, Any]:
    act = j(detail.act)
    if not is_author:
        # ActDetailRestricted：其余字段不出现（30-contracts/01 §12）
        awaiting = None
        for r in detail.runs:
            if r.status == "awaiting_human" and r.awaiting:
                awaiting = {"seat_id": r.awaiting.seat_id}
        return {
            "act": act,
            "record": {"present_seat_ids": list(detail.record.present_seat_ids), "kind": detail.record.kind},
            "runs": [run_dto(r, is_author=False) for r in detail.runs],
            "awaiting": awaiting,
        }
    return {
        "act": act,
        "record": j(detail.record),
        "runs": [run_dto(r) for r in detail.runs],
        "candidates": j(detail.candidates),
        "conflicts": j(detail.conflicts),
        "reminders": j(detail.reminders),
        "quote": j(quote),
        "capabilities": detail.capabilities,
    }


def task_resource(h: TaskHandle) -> dict[str, Any]:
    """``TaskHandle`` → 契约里的 TaskResource（30-contracts/01-rest-api.md §13）。"""
    return {
        "id": h.task_id,
        "task_id": h.task_id,
        "kind": h.kind,
        "status": h.status,
        "ref": {"type": h.ref.type, "id": h.ref.id} if h.ref else None,
        "progress": dict(h.progress),
        "result_ref": h.result_ref,
        "result": j(h.result) if h.result is not None else None,
        "error": {"code": h.error.code, "message": h.error.message} if h.error else None,
    }
