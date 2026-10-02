"""每请求模型调用计数器（X-LLM-Calls）。server 中间件 ``set(0)``，网关每次逻辑调用 ``bump()``。

值放在上下文变量里的**可变格子**中：网关的同步入口用 ``asyncio.run`` 跑协程，协程拿到的是上下文的副本，
格子是同一个，所以协程里的计数对调用方可见。对外保持 ``ContextVar[int]`` 的 ``get / set / reset`` 形状。
"""

from __future__ import annotations

from contextvars import ContextVar, Token


class _Counter:
    def __init__(self, name: str) -> None:
        self._var: ContextVar[list[int] | None] = ContextVar(name, default=None)

    def _cell(self) -> list[int]:
        cell = self._var.get()
        if cell is None:
            cell = [0]
            self._var.set(cell)
        return cell

    def get(self) -> int:
        return self._cell()[0]

    def set(self, value: int) -> Token[list[int] | None]:
        return self._var.set([value])

    def reset(self, token: Token[list[int] | None]) -> None:
        self._var.reset(token)


llm_call_count = _Counter("fireside_llm_call_count")


def bump() -> int:
    cell = llm_call_count._cell()
    cell[0] += 1
    return cell[0]


def reset() -> Token[list[int] | None]:
    return llm_call_count.set(0)


def current() -> int:
    return llm_call_count.get()
