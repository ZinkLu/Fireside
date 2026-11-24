"""Shared repository and transaction protocols."""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager
from typing import Protocol

from fireside_kernel.clock import Clock
from fireside_kernel.events import DomainEvent


class TransactionScope(Protocol):
    """Enter a short write transaction, joining an existing one when nested."""

    def __call__(self) -> AbstractAsyncContextManager[None]: ...


class Repositories(Protocol):
    @property
    def clock(self) -> Clock: ...

    def collect(self, event: DomainEvent) -> None:
        """Publish this event only after the outermost transaction commits."""
        ...


__all__ = ["Repositories", "TransactionScope"]
