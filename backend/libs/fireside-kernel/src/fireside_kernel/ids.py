"""Typed resource identifiers and monotonic ULIDs."""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Final, NewType

from fireside_kernel.errors import ErrorCode, ValidationError

logger = logging.getLogger(__name__)

WorldId = NewType("WorldId", str)
ModuleId = NewType("ModuleId", str)
ModuleVersionId = NewType("ModuleVersionId", str)
GameId = NewType("GameId", str)
GameEventId = NewType("GameEventId", str)
KnowledgeId = NewType("KnowledgeId", str)
EntityId = NewType("EntityId", str)
SeatId = NewType("SeatId", str)
UsageId = NewType("UsageId", str)
PrincipalId = NewType("PrincipalId", str)
InviteId = NewType("InviteId", str)
MediaAssetId = NewType("MediaAssetId", str)
TaskId = NewType("TaskId", str)
AgentTraceId = NewType("AgentTraceId", str)
AuthoringSessionId = NewType("AuthoringSessionId", str)
AuthoringMessageId = NewType("AuthoringMessageId", str)
AuthoringProposalId = NewType("AuthoringProposalId", str)
RuleSnapshotId = NewType("RuleSnapshotId", str)

# Only persistent entity types expose their prefixes.
PREFIXES: Final[dict[str, str]] = {
    "wld": "World",
    "mod": "Module",
    "mvr": "ModuleVersion",
    "gam": "Game",
    "gev": "GameEvent",
    "gkn": "KnowledgeEntry",
    "ent": "Entity",
    "seat": "Seat",
    "use": "UsageRecord",
    "prn": "Principal",
    "inv": "Invite",
    "med": "MediaAsset",
    "aus": "AuthoringSession",
    "aum": "AuthoringMessage",
    "aup": "AuthoringProposal",
    "tsk": "Task",
    "agt": "AgentTrace",
    "rsn": "RuleSnapshot",
    "dev": "DomainEvent",
    "frm": "RealtimeFrame",
}

_CROCKFORD: Final[str] = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ULID_LEN: Final[int] = 26


class _MonotonicUlid:
    """Generate sortable IDs even when multiple are requested within one millisecond."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_ms = -1
        self._last_rand = 0

    def next(self, now_ms: int | None = None) -> str:
        with self._lock:
            ms = int(time.time() * 1000) if now_ms is None else now_ms
            if ms <= self._last_ms:
                ms = self._last_ms
                self._last_rand += 1
                if self._last_rand >= (1 << 80):
                    raise RuntimeError("ULID random component overflow within one millisecond")
            else:
                self._last_ms = ms
                self._last_rand = int.from_bytes(os.urandom(10), "big") >> 1  # Reserve space for monotonic increments.
            value = (ms << 80) | self._last_rand
        out = []
        for _ in range(_ULID_LEN):
            out.append(_CROCKFORD[value & 0x1F])
            value >>= 5
        return "".join(reversed(out))


_generator = _MonotonicUlid()


def new_id(prefix: str) -> str:
    """Create a prefixed resource identifier."""
    if prefix not in PREFIXES:
        raise ValueError(f"unknown id prefix: {prefix!r}")
    return f"{prefix}_{_generator.next()}"


def parse_id(value: str, expected_prefix: str) -> str:
    """Validate the identifier format and prefix."""
    prefix, sep, body = value.partition("_")
    if not sep or prefix != expected_prefix or len(body) != _ULID_LEN or any(c not in _CROCKFORD for c in body):
        logger.debug("parse_id rejected value=%r expected_prefix=%s", value, expected_prefix)
        raise ValidationError(
            f"Invalid identifier: {value!r}",
            details={"expected_prefix": expected_prefix, "value": value, "code": ErrorCode.E_VALIDATION.value},
        )
    return value


def new_world_id() -> WorldId:
    return WorldId(new_id("wld"))


def new_module_id() -> ModuleId:
    return ModuleId(new_id("mod"))


def new_module_version_id() -> ModuleVersionId:
    return ModuleVersionId(new_id("mvr"))


def new_game_id() -> GameId:
    return GameId(new_id("gam"))


def new_game_event_id() -> GameEventId:
    return GameEventId(new_id("gev"))


def new_knowledge_id() -> KnowledgeId:
    return KnowledgeId(new_id("gkn"))


def new_entity_id() -> EntityId:
    return EntityId(new_id("ent"))


def new_seat_id() -> SeatId:
    return SeatId(new_id("seat"))


def new_usage_id() -> UsageId:
    return UsageId(new_id("use"))


def new_principal_id() -> PrincipalId:
    return PrincipalId(new_id("prn"))


def new_invite_id() -> InviteId:
    return InviteId(new_id("inv"))


def new_media_asset_id() -> MediaAssetId:
    return MediaAssetId(new_id("med"))


def new_task_id() -> TaskId:
    return TaskId(new_id("tsk"))


def new_agent_trace_id() -> AgentTraceId:
    return AgentTraceId(new_id("agt"))


def new_authoring_session_id() -> AuthoringSessionId:
    return AuthoringSessionId(new_id("aus"))


def new_authoring_message_id() -> AuthoringMessageId:
    return AuthoringMessageId(new_id("aum"))


def new_authoring_proposal_id() -> AuthoringProposalId:
    return AuthoringProposalId(new_id("aup"))
