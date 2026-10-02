from __future__ import annotations

import pytest
from fireside_llm import InMemorySecretsStore, UsageQuery
from fireside_llm.counters import llm_call_count
from fireside_llm.testing import TestProviderControl
from fireside_mediagen import MediagenConfig, build_media_gateway
from fireside_mediagen.testing import MediaTestControl
from fireside_store.orm.transaction import transaction_scope
from fireside_store.testing import Env, make_env


class MEnv:
    def __init__(self, env: Env) -> None:
        self.env = env
        self.repos = env.repos
        self.clock = env.clock
        self.events = env.events

    async def rows(self, **filters):
        return await self.repos.usage.list(UsageQuery(**filters), limit=1000)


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
async def menv(tmp_path) -> MEnv:
    env = await make_env(tmp_path)
    yield MEnv(env)
    await env.db.dispose()


@pytest.fixture
def make_media(menv):
    def _make(config: MediagenConfig | None = None, *, secrets=None, transport=None, sleep=None):
        return build_media_gateway(
            config or MediagenConfig(model="test"),
            repos=menv.repos,
            transaction=transaction_scope,
            clock=menv.clock,
            secrets=secrets or InMemorySecretsStore(),
            transport=transport,
            sleep=sleep or (lambda s: None),
        )

    return _make
