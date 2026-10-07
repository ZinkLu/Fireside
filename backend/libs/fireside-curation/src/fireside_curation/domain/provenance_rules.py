"""出处 → 归属（闸二，INV-5，D-008；03-domain-model.md §11.9）。全部纯函数，零 LLM。"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Protocol

from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import EntityId, SeatId
from fireside_world.domain.model import AuthorRole, Knowledge, Layer, Presentation, default_presentation

logger = logging.getLogger(__name__)


class _EvidenceAuthor(Protocol):
    @property
    def kind(self) -> str: ...


class Evidence(Protocol):
    """证据条目的结构（channel ``Event`` 满足）：作者与受众快照。"""

    @property
    def author(self) -> _EvidenceAuthor: ...
    @property
    def audience_seat_ids(self) -> Sequence[SeatId]: ...


class CandidateRejected(ValidationError):
    """草稿没有可用证据（为空 / 全为系统事件 / 都不在本幕）——该条不入库。"""

    # details 与 DomainError 一致：开放 JSON
    def __init__(self, reason: str, details: Mapping[str, Any] | None = None) -> None:
        super().__init__(f"这条候选没有可用的出处：{reason}", details)
        self.reason = reason


def _role_of(item: Evidence | str) -> str:
    """证据条目 → 作者角色。接受 channel ``Event``（看 ``author.kind``）或角色字符串（导入流水线复用）。"""
    if isinstance(item, str):
        return item
    author = getattr(item, "author", None)
    kind = getattr(author, "kind", None)
    if kind is None:
        raise ValidationError("无法识别证据的作者", {"item": repr(item)})
    return str(kind)


def author_role_of(evidence: Sequence[Evidence | str]) -> AuthorRole:
    """``{driver}`` → driver；只要有席位参与 → seat（保守方向）；``{importer}`` → importer；纯 system → 拒绝。"""
    roles = {_role_of(e) for e in evidence}
    if not roles:
        raise CandidateRejected("no evidence")
    authored = roles - {"system"}
    if not authored:
        raise CandidateRejected("system-only evidence", {"roles": sorted(roles)})
    if "seat" in authored:
        return "seat"
    if "driver" in authored:
        return "driver"
    if "importer" in authored:
        return "importer"
    raise CandidateRejected("unknown author roles", {"roles": sorted(roles)})


def default_layer(author_role: str) -> Layer:
    return "world" if author_role in ("driver", "importer") else "channel"


def default_known_by(
    evidence: Iterable[Evidence], seat_entity_map: Mapping[SeatId, EntityId | None]
) -> tuple[EntityId, ...]:
    """∪ 证据事件受众对应的角色；驱动席（映射为 None）与未知席位剔除。结果排序去重。"""
    seats: set[SeatId] = set()
    for e in evidence:
        seats.update(e.audience_seat_ids or ())
    out = {v for s in seats if (v := seat_entity_map.get(s))}
    return tuple(sorted(out))


def default_knowledge(layer: Layer, author_role: str, known_by: Sequence[EntityId]) -> tuple[Knowledge, Presentation]:
    """§4.2 表：world × driver/importer → common/boxed；其余 → secret(known_by)/gm_notes。"""
    if layer == "world" and author_role in ("driver", "importer"):
        k = Knowledge(scope="common")
    else:
        k = Knowledge(scope="secret", known_by=tuple(dict.fromkeys(known_by)))
    return k, default_presentation(k)
