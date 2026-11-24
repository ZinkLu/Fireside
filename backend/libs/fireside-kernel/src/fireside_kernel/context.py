"""Request and transaction context variables."""

from __future__ import annotations

from contextvars import ContextVar

trace_id: ContextVar[str | None] = ContextVar("fireside_trace_id", default=None)
request_id: ContextVar[str | None] = ContextVar("fireside_request_id", default=None)

# The store sets this flag while the current coroutine owns a write transaction.
# The gateway uses the flag to prevent model calls inside write transactions.
write_transaction: ContextVar[bool] = ContextVar("fireside_write_transaction", default=False)
