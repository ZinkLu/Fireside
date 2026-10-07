"""能力表、裁剪计划与推送可见性规则（13-access.md §4.2–4.4，15-server.md §4.7）。纯函数。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Final

from fireside_kernel import events as ke
from fireside_kernel.ids import EntityId, SeatId

from fireside_access.domain.model import Capability, RedactionPlan, ViewContext

logger = logging.getLogger(__name__)

ALL_CAPABILITIES: Final[frozenset[Capability]] = frozenset(Capability)
SEAT_OWNER_CAPABILITIES: Final[frozenset[Capability]] = frozenset(
    {
        Capability.human_turn_own_seat,
        Capability.read_own_profile,
        Capability.read_known_facts,
        Capability.switch_view,
    }
)
SEAT_GUEST_CAPABILITIES: Final[frozenset[Capability]] = SEAT_OWNER_CAPABILITIES - {Capability.switch_view}


def capabilities_for(view: ViewContext) -> frozenset[Capability]:
    if view.is_author:
        return ALL_CAPABILITIES if view.principal.is_owner and not view.is_guest else frozenset()
    return SEAT_GUEST_CAPABILITIES if view.is_guest else SEAT_OWNER_CAPABILITIES


SEAT_DROP_FIELDS: Final[dict[str, tuple[str, ...]]] = {
    "ActDetail": (
        "record.direction",
        "record.summary",
        "candidates",
        "conflicts",
        "reminders",
        "annotations",
        "quote",
        "usage",
        "capabilities.can_*",
        "runs.plan",
    ),
    "Seat": (
        "occupant.principal_id",
        "occupant.persona_kind",
        "occupant.player_persona",
    ),
    "Entity": ("profile.play_notes", "profile.sheet"),
    # 不是自己席位角色的人物：只留 name / aliases / summary / avatar
    "OtherEntity": ("profile", "attributes"),
    "Fact": ("presentation",),
    "MediaAsset": ("provenance.prompt_snapshot", "provenance.generation_id", "provenance.model"),
    "Run": ("plan",),
}


def redaction_for(view: ViewContext) -> RedactionPlan:
    if view.is_author:
        return RedactionPlan()
    return RedactionPlan(
        drop_fields=dict(SEAT_DROP_FIELDS),
        filter_events=True,
        filter_facts=True,
        filter_media=True,
        own_entity_id=view.entity_id,
    )


# ------------------------------------------------------------------ 推送可见性（INV-1 在推送侧的唯一判定点）
@dataclass(frozen=True)
class Everyone:
    pass


@dataclass(frozen=True)
class AuthorOnly:
    pass


@dataclass(frozen=True)
class Audience:
    seat_ids: frozenset[SeatId]


@dataclass(frozen=True)
class SeatOrAuthor:
    seat_id: SeatId


@dataclass(frozen=True)
class MembersOrAuthor:
    seat_ids: frozenset[SeatId]


@dataclass(frozen=True)
class Knowledge:
    scope: str
    known_by: frozenset[EntityId]


VisibilityRule = Everyone | AuthorOnly | Audience | SeatOrAuthor | MembersOrAuthor | Knowledge


def should_deliver(view: ViewContext, rule: VisibilityRule) -> bool:
    if isinstance(rule, Everyone):
        return True
    if view.is_author:
        return True
    if isinstance(rule, AuthorOnly):
        return False
    if isinstance(rule, Audience | MembersOrAuthor):
        return view.effective_seat_id is not None and view.effective_seat_id in rule.seat_ids
    if isinstance(rule, SeatOrAuthor):
        return view.effective_seat_id is not None and view.effective_seat_id == rule.seat_id
    if isinstance(rule, Knowledge):
        return rule.scope == "common" or (view.entity_id is not None and view.entity_id in rule.known_by)
    logger.warning("unknown visibility rule %r → not delivered", rule)
    return False


_AUTHOR_ONLY = (
    ke.ActOpened,
    ke.SummaryReady,
    ke.CandidateDecided,
    ke.ConflictResolved,
    ke.BranchCreated,
    ke.BranchUpdated,
    ke.ReminderRaised,
    ke.UsageRecorded,
    ke.ExportReady,
    ke.ImportProgressed,
)
_EVERYONE = (
    ke.ActCommitted,
    ke.ActDiscarded,
    ke.CanonChanged,
    ke.SeatChanged,
    ke.RunStarted,
    ke.RunProgressed,
    ke.RunSucceeded,
    ke.RunFailed,
    ke.RunCancelled,
)


def rule_for(event: ke.DomainEvent) -> VisibilityRule:
    """领域事件 → 可见性规则（15-server.md §4.7 表）。SubChannelClosed 的摘要部分由调用方另按 Audience 判定。"""
    if isinstance(event, ke.EventAppended):
        return Audience(frozenset(event.audience_seat_ids))
    if isinstance(event, ke.RunAwaitingHuman):
        return SeatOrAuthor(event.seat_id)
    if isinstance(event, ke.SubChannelOpened | ke.SubChannelClosed):
        return MembersOrAuthor(frozenset(event.member_seat_ids))
    if isinstance(event, ke.FactCreated | ke.FactTerminated):
        return Knowledge(event.knowledge_scope, frozenset(event.known_by))
    if isinstance(event, _EVERYONE):
        return Everyone()
    if isinstance(event, _AUTHOR_ONLY):
        return AuthorOnly()
    return AuthorOnly()
