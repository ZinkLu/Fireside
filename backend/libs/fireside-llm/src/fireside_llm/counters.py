"""每请求模型调用计数器（X-LLM-Calls）。server 中间件 ``reset()``，网关每次调用 ``bump()``。"""

from __future__ import annotations

from contextvars import ContextVar, Token

llm_call_count: ContextVar[int] = ContextVar("fireside_llm_call_count", default=0)


def bump() -> int:
    value = llm_call_count.get() + 1
    llm_call_count.set(value)
    return value


def reset() -> Token[int]:
    return llm_call_count.set(0)


def current() -> int:
    return llm_call_count.get()
