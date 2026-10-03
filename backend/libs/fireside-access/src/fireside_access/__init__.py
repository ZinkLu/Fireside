"""fireside-access：主体、邀请、会话、视角裁决与能力表（design/10-backend/13-access.md）。

依赖：kernel / channel。access 不复制过滤逻辑：它只产出 ``ViewContext``，事件与设定的过滤由 channel / world 完成。
"""

from fireside_access.application.authorize import (
    AuthorizeService,
    capabilities,
    redaction,
    require,
    require_own_seat,
)
from fireside_access.application.invites import InviteService
from fireside_access.application.resolve_view import ViewResolverService
from fireside_access.application.startup_guard import is_loopback_bind, startup_guard
from fireside_access.application.tokens import constant_time_eq, hash_token, parse_bearer
from fireside_access.config import AccessConfig
from fireside_access.domain.model import (
    Authenticated,
    AuthRequired,
    Capability,
    ClaimedSession,
    Invite,
    Principal,
    RedactionPlan,
    Session,
    ViewContext,
    ViewKind,
)
from fireside_access.domain.policy import (
    ALL_CAPABILITIES,
    Audience,
    AuthorOnly,
    Everyone,
    Knowledge,
    MembersOrAuthor,
    SeatOrAuthor,
    VisibilityRule,
    rule_for,
    should_deliver,
)
from fireside_access.domain.ports import AccessRepos

KnowledgeRule = Knowledge

__all__ = [
    "ALL_CAPABILITIES",
    "AccessRepos",
    "AccessConfig",
    "Audience",
    "AuthRequired",
    "AuthorizeService",
    "Authenticated",
    "AuthorOnly",
    "Capability",
    "ClaimedSession",
    "Everyone",
    "Invite",
    "InviteService",
    "Knowledge",
    "KnowledgeRule",
    "MembersOrAuthor",
    "Principal",
    "RedactionPlan",
    "SeatOrAuthor",
    "Session",
    "ViewContext",
    "ViewKind",
    "ViewResolverService",
    "VisibilityRule",
    "capabilities",
    "constant_time_eq",
    "hash_token",
    "is_loopback_bind",
    "parse_bearer",
    "redaction",
    "require",
    "require_own_seat",
    "rule_for",
    "should_deliver",
    "startup_guard",
]
