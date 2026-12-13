"""Request-scoped model call counters."""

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
