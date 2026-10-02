"""路由公共依赖：容器、视角（ViewContext）、事务助手。"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from fastapi import Depends, Query, Request
from fireside_kernel.errors import DomainError, ErrorCode, NotFound, VisibilityDenied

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


def resolve_view(request: Request, c: Container, as_seat: str | None, channel_id: str | None) -> View:
    """委托 ``fireside_access.resolve_view``：拥有者可切视角；客人强制绑定席位（D-015）。"""
    import fireside_access as acc

    principal = getattr(request.state, "principal", None)
    session = getattr(request.state, "session", None)
    if principal is None:  # 未经认证中间件（如测试直连）：视为本机拥有者
        with c.uow() as u:
            principal = acc.ensure_owner(u)
            u.commit()
    with c.uow(readonly=True) as u:
        vc = acc.resolve_view(u, principal=principal, as_seat=as_seat or None, channel_id=channel_id, session=session)
        channel = vc.channel_id
        if not vc.is_author and channel is None and vc.effective_seat_id:
            seat = u.seats.get(vc.effective_seat_id)
            channel = seat.channel_id if seat else None
    return View(
        principal_id=principal.id,
        is_guest=vc.is_guest,
        is_author=vc.is_author,
        seat_id=vc.effective_seat_id,
        entity_id=vc.entity_id,
        channel_id=channel,
    )


def view_dep(request: Request, as_seat: str | None = Query(default=None)) -> View:
    c = get_container(request)
    channel_id = request.path_params.get("channel_id")
    return resolve_view(request, c, as_seat, channel_id)


def author_view(view: View = Depends(view_dep)) -> View:
    view.require_author()
    return view


@contextmanager
def write(c: Container) -> Iterator[Any]:
    with c.uow() as u:
        yield u
        u.commit()


@contextmanager
def read(c: Container) -> Iterator[Any]:
    with c.uow(readonly=True) as u:
        yield u


def channel_of_act(u: Any, act_id: str) -> str:
    act = u.acts.get(act_id)
    if act is None:
        raise NotFound("act", act_id)
    return act.channel_id


def ensure_view_channel(view: View, channel_id: str) -> None:
    if not view.is_author and view.channel_id and view.channel_id != channel_id:
        raise VisibilityDenied("这部剧本不在你的视角里")


__all__ = ["DomainError", "ErrorCode", "View", "author_view", "get_container", "read", "view_dep", "write"]
