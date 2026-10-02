from __future__ import annotations

import pytest
from fireside_kernel.clock import FrozenClock
from fireside_kernel.events import DomainEvent
from fireside_llm import InMemorySecretsStore
from fireside_llm.counters import llm_call_count
from fireside_llm.testing import TestProviderControl
from fireside_mediagen import MediagenConfig, build_media_gateway
from fireside_mediagen.testing import MediaTestControl
from fireside_store.db import Database
from fireside_store.uow import UnitOfWorkFactory


class MEnv:
    def __init__(self) -> None:
        self.db = Database(":memory:")
        self.db.migrate()
        self.clock = FrozenClock()
        self.uow = UnitOfWorkFactory(self.db, clock=self.clock)
        self.events: list[DomainEvent] = []
        self.uow.bus.subscribe(DomainEvent, self.events.append)

    def rows(self, **filters):
        with self.uow(readonly=True) as u:
            return u.usage.list(limit=1000, **filters)


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.delenv("FIRESIDE_MODEL", raising=False)
    MediaTestControl.reset()
    TestProviderControl.reset()
    token = llm_call_count.set(0)
    yield
    MediaTestControl.reset()
    TestProviderControl.reset()
    llm_call_count.reset(token)


@pytest.fixture
def menv() -> MEnv:
    return MEnv()


@pytest.fixture
def make_media(menv):
    def _make(config: MediagenConfig | None = None, *, secrets=None, transport=None, sleep=None):
        return build_media_gateway(
            config or MediagenConfig(model="test"),
            uow_factory=menv.uow,
            clock=menv.clock,
            secrets=secrets or InMemorySecretsStore(),
            transport=transport,
            sleep=sleep or (lambda s: None),
        )

    return _make
