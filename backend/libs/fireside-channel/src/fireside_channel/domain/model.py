"""channel 实体（03-domain-model.md §4，05-channel.md §2）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from fireside_kernel.ids import ActId, ChannelId, EntityId, EventId, PrincipalId, RunId, SeatId, SubChannelId, WorldId
from fireside_kernel.triple import Triple

from fireside_channel.domain.permissions.matrix import PermissionMatrix

ChannelStatus = Literal["active", "completed", "archived"]
SeatRole = Literal["character", "driver"]
OccupantKind = Literal["agent", "human", "vacant"]
SubChannelKind = Literal["private", "director", "adjudication", "ooc"]
EventKind = Literal[
    "narration",
    "speech",
    "action",
    "direction_note",
    "degraded_summary",
    "adjudication_process",
    "adjudication_result",
    "ooc",
    "system",
    "request",
    "inner_monologue",  # 角色的内心独白：受众只有本席位（20-agents.md §5，D-055）
]
AuthorKind = Literal["seat", "driver", "system"]


@dataclass(frozen=True, kw_only=True)
class AdjudicationSettings:
    reveal: Literal["outcome_only", "margin_band", "numbers"] = "margin_band"
    rules_engine: str = "generic-d20"


@dataclass(frozen=True, kw_only=True)
class InsightSettings:
    suspension_threshold: int = 5
    dead_fact_threshold: int = 5


@dataclass(frozen=True, kw_only=True)
class VoiceOverSettings:
    """稿纸配音（19-media.md §4.9）：``auto`` = 新的旁白、台词与动作落到稿纸后自动配音（按字数计费）。"""

    auto: bool = False


@dataclass(frozen=True, kw_only=True)
class ChannelSettings:
    parallel_limit: int | None = None
    rounds_default: int = 2
    quote_before_run: bool | None = None
    cue_level_default: Literal["none", "observable_cue"] = "none"
    semantic_conflicts: bool = False
    cue_on_failure: Literal["first", "omit"] = "first"
    adjudication: AdjudicationSettings = field(default_factory=AdjudicationSettings)
    insight: InsightSettings = field(default_factory=InsightSettings)
    voice: VoiceOverSettings = field(default_factory=VoiceOverSettings)


@dataclass(frozen=True, kw_only=True)
class Channel:
    id: ChannelId
    world_id: WorldId
    title: str
    permissions: PermissionMatrix
    status: ChannelStatus = "active"
    settings: ChannelSettings = field(default_factory=ChannelSettings)
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class PlayerPersona:
    archetype: Literal["fighter", "socializer", "explorer", "breaker", "rules_lawyer"] = "explorer"
    notes: str = ""


@dataclass(frozen=True, kw_only=True)
class Occupant:
    """判别字段 ``kind``：agent | human | vacant（与交换格式的 occupant_kind 一致）。"""

    kind: OccupantKind = "agent"
    principal_id: PrincipalId | None = None  # human
    persona_kind: Literal["character", "player"] | None = None  # agent：缺省继承矩阵
    player_persona: PlayerPersona | None = None


@dataclass(frozen=True, kw_only=True)
class Seat:
    id: SeatId
    channel_id: ChannelId
    role: SeatRole
    entity_id: EntityId | None
    occupant: Occupant
    sort_order: int
    created_at: datetime


@dataclass(frozen=True, kw_only=True)
class SubChannel:
    id: SubChannelId
    channel_id: ChannelId
    act_id: ActId
    kind: SubChannelKind
    member_seat_ids: tuple[SeatId, ...]
    status: Literal["open", "closed"] = "open"
    opened_by: Literal["driver", "agent_request"] = "driver"
    cue_level: Literal["none", "observable_cue"] = "none"
    place_hint: str | None = None
    summary_event_id: EventId | None = None
    run_id: RunId | None = None
    created_at: datetime
    closed_at: datetime | None = None


@dataclass(frozen=True, kw_only=True)
class Author:
    """标签联合：``{kind: seat, seat_id}`` / ``{kind: driver}``（内部解析为驱动席，D-019）/ ``{kind: system}``。"""

    kind: AuthorKind
    seat_id: SeatId | None = None

    @staticmethod
    def seat(seat_id: SeatId) -> Author:
        return Author(kind="seat", seat_id=seat_id)

    @staticmethod
    def driver() -> Author:
        return Author(kind="driver")

    @staticmethod
    def system() -> Author:
        return Author(kind="system")


@dataclass(frozen=True, kw_only=True)
class Content:
    text: str
    structured: Triple | None = None


@dataclass(frozen=True, kw_only=True)
class Event:
    id: EventId
    channel_id: ChannelId
    sub_channel_id: SubChannelId | None
    act_id: ActId
    seq: int
    kind: EventKind
    author: Author
    content: Content
    audience_seat_ids: tuple[SeatId, ...]
    run_id: RunId | None = None
    created_at: datetime
    # 读侧附带（非持久字段）：所在子 channel 的 kind，便于作者视图与导出分层
    sub_channel_kind: str | None = None


@dataclass(frozen=True, kw_only=True)
class ActCast:
    present_seat_ids: frozenset[SeatId]
    is_draft: bool
    scene_place: str | None = None
    channel_id: ChannelId | None = None


@dataclass(frozen=True, kw_only=True)
class ScreenAct:
    act_id: ActId
    events: list[Event]


def seat_view(seat: Seat) -> dict[str, str | None]:
    return {"id": seat.id, "role": seat.role, "entity_id": seat.entity_id, "occupant_kind": seat.occupant.kind}
