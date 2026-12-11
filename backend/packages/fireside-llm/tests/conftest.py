from __future__ import annotations

# The gateway imports the Anthropic SDK lazily on the first request. Import it at collection time so
# wall-clock deadline tests do not count a cold SDK import as request time, whatever ran first on the worker.
import pydantic_ai.models.anthropic  # noqa: F401
import pytest
from fireside_llm.secrets import InMemorySecretsStore
from fireside_llm.config import LlmConfig
from fireside_models.llm import UsageQuery
from fireside_llm.gateway import build_gateway
from fireside_llm.counters import llm_call_count
from fireside_llm.testing import TestProviderControl
from fireside_store.orm.transaction import transaction_scope
from tests.support.env import Env, make_env


@pytest.fixture(autouse=True)
def _reset_control(monkeypatch):
    monkeypatch.delenv("FIRESIDE_MODEL", raising=False)
    TestProviderControl.reset(clear_responders=True)
    token = llm_call_count.set(0)
    yield
    TestProviderControl.reset(clear_responders=True)
    llm_call_count.reset(token)


@pytest.fixture
async def env(tmp_path) -> Env:
    e = await make_env(tmp_path)
    yield e
    await e.db.dispose()


@pytest.fixture
def make_gateway(env):
    sleeps: list[float] = []

    def _make(config: LlmConfig | None = None, *, secrets=None, transport=None, **kw):
        cfg = config or LlmConfig(model="test")
        gw = build_gateway(
            cfg,
            repos=env.repos,
            transaction=transaction_scope,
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
    async def _rows(env: Env, **filters):
        return await env.repos.usage.list(UsageQuery(**filters), limit=1000)

    return _rows
