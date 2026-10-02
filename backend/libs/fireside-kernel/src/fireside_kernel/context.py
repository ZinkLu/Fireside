"""请求 / 任务上下文（trace_id、request_id）。server 中间件设置，后台任务启动时拷贝上下文。"""

from __future__ import annotations

from contextvars import ContextVar

trace_id: ContextVar[str | None] = ContextVar("fireside_trace_id", default=None)
request_id: ContextVar[str | None] = ContextVar("fireside_request_id", default=None)

#: 当前协程是否处在写事务里（``fireside_store`` 的 ``@transaction`` 设置）。
#: 模型调用不得发生在写事务内（CONVENTIONS §3）：网关据此报错，而不必依赖 store。
write_transaction: ContextVar[bool] = ContextVar("fireside_write_transaction", default=False)
