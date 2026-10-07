"""主体、会话、邀请与视图（03-domain-model.md §9，13-access.md §2）。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Literal

from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.ids import ChannelId, EntityId, InviteId, PrincipalId, SeatId

PrincipalKind = Literal["owner", "guest"]


@dataclass(frozen=True, kw_only=True)
class Principal:
    id: PrincipalId
    kind: PrincipalKind
    display_name: str = ""
    avatar_ref: str | None = None
    created_at: datetime

    @property
    def is_owner(self) -> bool:
        return self.kind == "owner"


@dataclass(frozen=True, kw_only=True)
class Session:
    """只存 token 的 sha256；明文只在 claim 时返回一次。"""

    token_hash: str
    principal_id: PrincipalId
    bound_seat_id: SeatId | None = None
    expires_at: datetime
    created_at: datetime


@dataclass(frozen=True, kw_only=True)
class Invite:
    id: InviteId
    channel_id: ChannelId
    seat_id: SeatId
    token_hash: str
    expires_at: datetime
    claimed_by: PrincipalId | None = None
    claimed_at: datetime | None = None
    created_at: datetime


class ViewKind(StrEnum):
    author = "author"
    seat = "seat"


class Capability(StrEnum):
    read_author_layer = "read_author_layer"  # 方向 / 总结 / 候选 / 冲突 / 提醒 / 批注 / 花费
    read_timeline = "read_timeline"  # 平行线树、对照、诊断
    read_all_sub_channels = "read_all_sub_channels"
    manage_channel = "manage_channel"  # 设置 / 矩阵 / 席位 / 导出 / 导入
    drive = "drive"  # 开幕 / 开跑 / 旁白 / 定稿 / 开子场次 / 决策
    human_turn_own_seat = "human_turn_own_seat"
    read_own_profile = "read_own_profile"
    read_known_facts = "read_known_facts"
    switch_view = "switch_view"  # 拥有者可随时切换；客人不可


@dataclass(frozen=True, kw_only=True)
class ViewContext:
    principal: Principal
    channel_id: ChannelId | None = None
    view: ViewKind = ViewKind.author
    effective_seat_id: SeatId | None = None  # view == seat 时必有
    entity_id: EntityId | None = None  # 该席位的角色（供 world.facts_known）
    is_guest: bool = False

    @property
    def is_author(self) -> bool:
        return self.view == ViewKind.author

    @property
    def effective_entity_id(self) -> EntityId | None:
        return self.entity_id


@dataclass(frozen=True, kw_only=True)
class RedactionPlan:
    """§4.2 策略表右列的机器形态：server 的 DTO 构造器按它裁剪。"""

    drop_fields: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    filter_events: bool = False
    filter_facts: bool = False
    filter_media: bool = False
    own_entity_id: EntityId | None = None

    @property
    def is_empty(self) -> bool:
        return not (self.drop_fields or self.filter_events or self.filter_facts or self.filter_media)


@dataclass(frozen=True, kw_only=True)
class Authenticated:
    principal: Principal
    session: Session | None = None


@dataclass(frozen=True, kw_only=True)
class ClaimedSession:
    session: Session
    principal: Principal
    token: str  # 明文，只返回这一次


class AuthRequired(DomainError):
    def __init__(self, message: str = "需要先登录", details: Mapping[str, object] | None = None) -> None:
        super().__init__(ErrorCode.E_AUTH_REQUIRED, message, details)
