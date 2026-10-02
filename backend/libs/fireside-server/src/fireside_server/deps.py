"""路由公共依赖：容器、视角（ViewContext）、事务助手。"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import Depends, Query, Request
from fireside_kernel.errors import DomainError, ErrorCode, NotFound, VisibilityDenied
from fireside_store.orm.transaction import transaction_scope
from fireside_store.repositories import SqlRepositories

if TYPE_CHECKING:
    from fireside_server.container import Container

logger = logging.getLogger(__name__)


def get_container(request: Request) -> Container:
    return request.app.state.container


@dataclass(frozen=True)
class View:
    """每请求一个视角（15-server.md §2 ViewContext）。可见性由服务端裁决（A9 / D-015）。"""

    principal_id: str | None
    is_guest: bool
    is_author: bool
    seat_id: str | None = None
    entity_id: str | None = None
    channel_id: str | None = None

    def require_author(self) -> None:
        if not self.is_author:
            raise VisibilityDenied("先回到作者视图")


async def resolve_view(request: Request, c: Container, as_seat: str | None, channel_id: str | None) -> View:
    """委托 ``fireside_access.resolve_view``：拥有者可切视角；客人强制绑定席位（D-015）。"""
    import fireside_access as acc

    principal = getattr(request.state, "principal", None)
    session = getattr(request.state, "session", None)
    if principal is None:  # 未经认证中间件（如测试直连）：视为本机拥有者
        async with transaction_scope():
            principal = await acc.ensure_owner(c.repos)
    repos = c.repos
    vc = await acc.resolve_view(
        repos, principal=principal, as_seat=as_seat or None, channel_id=channel_id, session=session
    )
    channel = vc.channel_id
    if not vc.is_author and channel is None and vc.effective_seat_id:
        seat = await repos.seats.get(vc.effective_seat_id)
        channel = seat.channel_id if seat else None
    return View(
        principal_id=principal.id,
        is_guest=vc.is_guest,
        is_author=vc.is_author,
        seat_id=vc.effective_seat_id,
        entity_id=vc.entity_id,
        channel_id=channel,
    )


async def view_dep(request: Request, as_seat: str | None = Query(default=None)) -> View:
    c = get_container(request)
    channel_id = request.path_params.get("channel_id")
    return await resolve_view(request, c, as_seat, channel_id)


def author_view(view: View = Depends(view_dep)) -> View:
    view.require_author()
    return view


@asynccontextmanager
async def write(c: Container) -> AsyncGenerator[SqlRepositories, None]:
    """路由里的写事务：``async async with write(c) as repos: …``（块结束提交，异常回滚，领域事件提交后派发）。"""
    async with transaction_scope():
        yield c.repos


@asynccontextmanager
async def read(c: Container) -> AsyncGenerator[SqlRepositories, None]:
    """只读：不开事务（逐语句自动提交，看到最新已提交的数据；会话随请求任务结束而关闭）。"""
    yield c.repos


async def channel_of_act(u: SqlRepositories, act_id: str) -> str:
    act = await u.acts.get(act_id)
    if act is None:
        raise NotFound("act", act_id)
    return act.channel_id


def ensure_view_channel(view: View, channel_id: str) -> None:
    if not view.is_author and view.channel_id and view.channel_id != channel_id:
        raise VisibilityDenied("这部剧本不在你的视角里")


__all__ = ["DomainError", "ErrorCode", "View", "author_view", "get_container", "read", "view_dep", "write"]
