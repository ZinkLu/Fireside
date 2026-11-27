"""Resource identifiers: typed IDs, their prefixes and constructors, and stable derived IDs."""

from __future__ import annotations

import hashlib
from typing import Final, NewType

from fireside_kernel.ids import new_id, register_prefixes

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

#: Prefixes of persistent resources and realtime frames. The string formats are persisted and must not change.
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
    "frm": "RealtimeFrame",
}
register_prefixes(PREFIXES)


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


def stable_id(prefix: str, key: str) -> str:
    value = int.from_bytes(hashlib.sha256(key.encode()).digest()[:16])
    charset = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
    return prefix + "_" + "".join(charset[(value >> (5 * i)) & 31] for i in reversed(range(26)))
