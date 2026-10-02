from __future__ import annotations

import pytest
from fireside_llm import InMemorySecretsStore, LlmConfig, build_gateway
from fireside_llm.counters import llm_call_count
from fireside_llm.testing import TestProviderControl
from fireside_store.db import Database
from fireside_store.uow import UnitOfWorkFactory
from fireside_kernel.clock import FrozenClock
from fireside_kernel.events import DomainEvent


class Env:
    def __init__(self) -> None:
        self.db = Database(":memory:")
        self.db.migrate()
        self.clock = FrozenClock()
        self.uow = UnitOfWorkFactory(self.db, clock=self.clock)
        self.events: list[DomainEvent] = []
        self.uow.bus.subscribe(DomainEvent, self.events.append)


@pytest.fixture(autouse=True)
def _reset_control(monkeypatch):
    monkeypatch.delenv("FIRESIDE_MODEL", raising=False)
    TestProviderControl.reset()
    token = llm_call_count.set(0)
    yield
    TestProviderControl.reset()
    llm_call_count.reset(token)


@pytest.fixture
def env() -> Env:
    return Env()


@pytest.fixture
def make_gateway(env):
    sleeps: list[float] = []

    def _make(config: LlmConfig | None = None, *, secrets=None, transport=None, **kw):
        cfg = config or LlmConfig(model="test")
        gw = build_gateway(
            cfg,
            uow_factory=env.uow,
            clock=env.clock,
            secrets=secrets or InMemorySecretsStore(),
            transport=transport,
            sleep=kw.pop("sleep", sleeps.append),
            **kw,
        )
        gw.sleeps = sleeps
        return gw

    return _make


@pytest.fixture
def usage_rows():
    def _rows(env: Env, **filters):
        with env.uow(readonly=True) as u:
            return u.usage.list(limit=1000, **filters)

    return _rows
