"""请求 / 任务上下文（trace_id、request_id）。server 中间件设置，后台任务启动时拷贝上下文。"""

from __future__ import annotations

from contextvars import ContextVar

trace_id: ContextVar[str | None] = ContextVar("fireside_trace_id", default=None)
request_id: ContextVar[str | None] = ContextVar("fireside_request_id", default=None)
