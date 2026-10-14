"""带类型前缀的单调 ULID（design/00-foundation/03-domain-model.md §2，10-backend/01-kernel.md §4.1）。

格式 ``<prefix>_<26 位 Crockford base32>``；同一毫秒内随机部分单调递增，保证字符串序 = 生成序。
"""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Final, NewType

from fireside_kernel.errors import ErrorCode, ValidationError

logger = logging.getLogger(__name__)

WorldId = NewType("WorldId", str)
EntityId = NewType("EntityId", str)
FactId = NewType("FactId", str)
TerminationId = NewType("TerminationId", str)
ChannelId = NewType("ChannelId", str)
SeatId = NewType("SeatId", str)
SubChannelId = NewType("SubChannelId", str)
EventId = NewType("EventId", str)
ActId = NewType("ActId", str)
BranchId = NewType("BranchId", str)
RunId = NewType("RunId", str)
CandidateId = NewType("CandidateId", str)
ConflictId = NewType("ConflictId", str)
ReminderId = NewType("ReminderId", str)
AnnotationId = NewType("AnnotationId", str)
UsageId = NewType("UsageId", str)
ExportId = NewType("ExportId", str)
ImportId = NewType("ImportId", str)
ImportItemId = NewType("ImportItemId", str)
PrincipalId = NewType("PrincipalId", str)
InviteId = NewType("InviteId", str)
MediaAssetId = NewType("MediaAssetId", str)
BindingId = NewType("BindingId", str)
StylePresetId = NewType("StylePresetId", str)
GenerationId = NewType("GenerationId", str)
VoiceProfileId = NewType("VoiceProfileId", str)
TaskId = NewType("TaskId", str)
AgentProfileId = NewType("AgentProfileId", str)
AgentTraceId = NewType("AgentTraceId", str)
ThemeTemplateId = NewType("ThemeTemplateId", str)
AuthoringSessionId = NewType("AuthoringSessionId", str)
AuthoringMessageId = NewType("AuthoringMessageId", str)
AuthoringProposalId = NewType("AuthoringProposalId", str)
WorkId = NewType("WorkId", str)
WorkVersionId = NewType("WorkVersionId", str)

# 前缀登记表：prefix → 实体说明。``dev`` / ``frm`` 只在进程内使用，不进对外的前缀表。
PREFIXES: Final[dict[str, str]] = {
    "wld": "World",
    "ent": "Entity",
    "fct": "Fact",
    "trm": "FactTermination",
    "chn": "Channel",
    "seat": "Seat",
    "sub": "SubChannel",
    "evt": "Event",
    "act": "Act",
    "brn": "Branch",
    "run": "Run",
    "cnd": "FactCandidate",
    "cfl": "Conflict",
    "rem": "Reminder",
    "ann": "Annotation",
    "use": "UsageRecord",
    "exp": "ExportJob",
    "imp": "ImportJob",
    "itm": "ImportItem",
    "prn": "Principal",
    "inv": "Invite",
    "med": "MediaAsset",
    "bnd": "MediaBinding",
    "sty": "StylePreset",
    "thm": "ThemeTemplate",
    "aus": "AuthoringSession",
    "aum": "AuthoringMessage",
    "aup": "AuthoringProposal",
    "wrk": "Work",
    "wvr": "WorkVersion",
    "gen": "GenerationJob",
    "vox": "VoiceProfile",
    "tsk": "Task",
    "agp": "AgentProfile",
    "agt": "AgentTrace",
    "dev": "DomainEvent",
    "frm": "RealtimeFrame",
}

_CROCKFORD: Final[str] = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ULID_LEN: Final[int] = 26


class _MonotonicUlid:
    """线程安全的单调 ULID 生成器。时钟回拨时沿用上次时间戳并递增随机部分。"""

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
                if self._last_rand >= (1 << 80):  # 理论路径
                    raise RuntimeError("ULID random component overflow within one millisecond")
            else:
                self._last_ms = ms
                self._last_rand = int.from_bytes(os.urandom(10), "big") >> 1  # 留出递增空间
            value = (ms << 80) | self._last_rand
        out = []
        for _ in range(_ULID_LEN):
            out.append(_CROCKFORD[value & 0x1F])
            value >>= 5
        return "".join(reversed(out))


_generator = _MonotonicUlid()


def new_id(prefix: str) -> str:
    """生成一个带前缀的 id。前缀必须在 ``PREFIXES`` 中登记。"""
    if prefix not in PREFIXES:
        raise ValueError(f"unknown id prefix: {prefix!r}")
    return f"{prefix}_{_generator.next()}"


def parse_id(value: str, expected_prefix: str) -> str:
    """校验 id 前缀与长度；失败抛 ``E_VALIDATION``。"""
    prefix, sep, body = value.partition("_")
    if not sep or prefix != expected_prefix or len(body) != _ULID_LEN or any(c not in _CROCKFORD for c in body):
        logger.debug("parse_id rejected value=%r expected_prefix=%s", value, expected_prefix)
        raise ValidationError(
            f"标识符格式不正确：{value!r}",
            details={"expected_prefix": expected_prefix, "value": value, "code": ErrorCode.E_VALIDATION.value},
        )
    return value


def prefix_of(value: str) -> str:
    return value.partition("_")[0]


def new_world_id() -> WorldId:
    return WorldId(new_id("wld"))


def new_work_id() -> WorkId:
    return WorkId(new_id("wrk"))


def new_work_version_id() -> WorkVersionId:
    return WorkVersionId(new_id("wvr"))


def new_entity_id() -> EntityId:
    return EntityId(new_id("ent"))


def new_fact_id() -> FactId:
    return FactId(new_id("fct"))


def new_termination_id() -> TerminationId:
    return TerminationId(new_id("trm"))


def new_channel_id() -> ChannelId:
    return ChannelId(new_id("chn"))


def new_seat_id() -> SeatId:
    return SeatId(new_id("seat"))


def new_sub_channel_id() -> SubChannelId:
    return SubChannelId(new_id("sub"))


def new_event_id() -> EventId:
    return EventId(new_id("evt"))


def new_act_id() -> ActId:
    return ActId(new_id("act"))


def new_branch_id() -> BranchId:
    return BranchId(new_id("brn"))


def new_run_id() -> RunId:
    return RunId(new_id("run"))


def new_candidate_id() -> CandidateId:
    return CandidateId(new_id("cnd"))


def new_conflict_id() -> ConflictId:
    return ConflictId(new_id("cfl"))


def new_reminder_id() -> ReminderId:
    return ReminderId(new_id("rem"))


def new_annotation_id() -> AnnotationId:
    return AnnotationId(new_id("ann"))


def new_usage_id() -> UsageId:
    return UsageId(new_id("use"))


def new_export_id() -> ExportId:
    return ExportId(new_id("exp"))


def new_import_id() -> ImportId:
    return ImportId(new_id("imp"))


def new_import_item_id() -> ImportItemId:
    return ImportItemId(new_id("itm"))


def new_principal_id() -> PrincipalId:
    return PrincipalId(new_id("prn"))


def new_invite_id() -> InviteId:
    return InviteId(new_id("inv"))


def new_media_asset_id() -> MediaAssetId:
    return MediaAssetId(new_id("med"))


def new_binding_id() -> BindingId:
    return BindingId(new_id("bnd"))


def new_style_preset_id() -> StylePresetId:
    return StylePresetId(new_id("sty"))


def new_generation_id() -> GenerationId:
    return GenerationId(new_id("gen"))


def new_voice_profile_id() -> VoiceProfileId:
    return VoiceProfileId(new_id("vox"))


def new_task_id() -> TaskId:
    return TaskId(new_id("tsk"))


def new_agent_profile_id() -> AgentProfileId:
    return AgentProfileId(new_id("agp"))


def new_agent_trace_id() -> AgentTraceId:
    return AgentTraceId(new_id("agt"))


def new_theme_template_id() -> ThemeTemplateId:
    return ThemeTemplateId(new_id("thm"))


def new_authoring_session_id() -> AuthoringSessionId:
    return AuthoringSessionId(new_id("aus"))


def new_authoring_message_id() -> AuthoringMessageId:
    return AuthoringMessageId(new_id("aum"))


def new_authoring_proposal_id() -> AuthoringProposalId:
    return AuthoringProposalId(new_id("aup"))
