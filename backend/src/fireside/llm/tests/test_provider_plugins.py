"""Provider plugins installed as distributions with entry points in the ``fireside.providers`` group."""

from __future__ import annotations

import logging
import sys
import textwrap

import httpx
import pytest
from fireside.llm.config import LlmConfig, ModelConfig, ProviderConfig, RetryConfig
from fireside.llm.providers import ProviderPlugin, discover_provider_plugins
from fireside.llm.secrets import InMemorySecretsStore
from fireside.models.llm import CallContext, Message, Purpose

MODULE = "acme_fireside_plugin"

#: A third-party plugin as it would ship: it imports Fireside's plugin contract and the failure types the gateway
#: classifies, and raises a retryable failure on its first request.
PLUGIN = """
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import RequestUsage

from fireside_llmkit.errors import ProviderTransient
from fireside.llm.providers import ProviderPlugin, get_current_metering
from fireside.models.llm import Availability, ModelSpec, Tier

seen = []


class Adapter:
    name = "acme"

    def __init__(self, ctx):
        seen.append(("adapter", ctx))

    def ping(self):
        return Availability(ok=True, detail="ok")

    def list_models(self):
        return [ModelSpec(id="acme:echo", provider="acme", tier=Tier.standard, price_in=3_000_000, price_out=15_000_000)]

    def close(self):
        seen.append(("close",))


def model_factory(ctx, spec):
    seen.append(("model", ctx, spec.id))

    def reply(messages, info):
        # The model is shared; the call it serves is the current metering.
        seen.append(("request", get_current_metering().purpose.value))
        if [entry[0] for entry in seen].count("request") == 1:
            raise ProviderTransient("acme", "overloaded", status=503, retry_after_s=2.0)
        return ModelResponse(
            parts=[TextPart(content="echo")], usage=RequestUsage(input_tokens=1000, output_tokens=200)
        )

    return FunctionModel(reply, model_name=spec.id)


plugin = ProviderPlugin(name="acme", adapter_factory=Adapter, model_factory=model_factory, requires_key=False)
same_name = ProviderPlugin(name="acme", adapter_factory=Adapter, model_factory=model_factory)


def make_plugin():
    return ProviderPlugin(name="acme-lazy", adapter_factory=Adapter, model_factory=model_factory)


openai_plugin = ProviderPlugin(name="openai", adapter_factory=Adapter, model_factory=model_factory)
endpoint_plugin = ProviderPlugin(name="acme:x", adapter_factory=Adapter, model_factory=model_factory)
not_a_plugin = object()
"""

ENTRY_POINTS = {
    "acme_fireside_plugin-1.0": f"""
        [fireside.providers]
        acme = {MODULE}:plugin
        acme-lazy = {MODULE}:make_plugin
        mismatch = {MODULE}:plugin
        openai = {MODULE}:openai_plugin
        acme:x = {MODULE}:endpoint_plugin
        broken = {MODULE}:missing
        other = {MODULE}:not_a_plugin

        [fireside.unrelated]
        ignored = {MODULE}:plugin
    """,
    # A second distribution registering a name that is already taken.
    "acme_fireside_duplicate-1.0": f"""
        [fireside.providers]
        acme = {MODULE}:same_name
    """,
}

MSGS = [Message(role="system", content="You are the narrator."), Message(role="user", content="Describe the hall.")]


@pytest.fixture
def installed_plugin(tmp_path, monkeypatch):
    """Install the plugin the way pip would: a module plus dist-info metadata on sys.path."""
    (tmp_path / f"{MODULE}.py").write_text(PLUGIN, encoding="utf-8")
    for dist, entry_points in ENTRY_POINTS.items():
        info = tmp_path / f"{dist}.dist-info"
        info.mkdir()
        name, _, version = dist.rpartition("-")
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", encoding="utf-8")
        (info / "entry_points.txt").write_text(textwrap.dedent(entry_points).lstrip(), encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    yield
    sys.modules.pop(MODULE, None)


def test_discovery_loads_only_valid_plugins_from_the_group(installed_plugin, caplog):
    caplog.set_level(logging.INFO, logger="fireside.llm.providers")
    plugins = discover_provider_plugins()
    assert sorted(plugins) == ["acme", "acme-lazy"]
    assert all(isinstance(p, ProviderPlugin) for p in plugins.values())
    assert plugins["acme"] is sys.modules[MODULE].plugin and not plugins["acme"].requires_key
    assert plugins["acme-lazy"].requires_key
    rejected = {
        r.getMessage().removeprefix("provider plugin could not be loaded: "): str(r.exc_info[1])
        for r in caplog.records
        if r.levelno == logging.ERROR and r.exc_info
    }
    assert rejected == {
        "acme": "Duplicate provider name",
        "acme:x": "Provider name conflicts with a built-in or configured endpoint",
        "broken": f"module '{MODULE}' has no attribute 'missing'",
        "mismatch": "Entry point must return a ProviderPlugin with the registered name",
        "openai": "Provider name conflicts with a built-in or configured endpoint",
        "other": "Entry point must return a ProviderPlugin with the registered name",
    }


async def test_plugin_model_is_routed_metered_and_retried(installed_plugin, env, make_gateway, usage_rows):
    transport = httpx.MockTransport(lambda request: httpx.Response(500))
    secrets = InMemorySecretsStore()
    gateway = make_gateway(
        LlmConfig(
            model="acme:echo",
            retry=RetryConfig(jitter=0),
            providers={"acme": ProviderConfig(kind="plugin")},
            models={"acme:echo": ModelConfig(provider="acme", model="echo", price_in=3_000_000, price_out=15_000_000)},
        ),
        secrets=secrets,
        transport=transport,
    )
    assert "acme" in gateway.adapters.providers() and "acme-lazy" not in gateway.adapters.providers()
    assert {"acme", "acme-lazy"} <= set(gateway.adapters.plugins)

    text, usage = await gateway.call(Purpose.gm_turn, MSGS, ctx=CallContext(game_id="gam_1"))

    assert text == "echo" and gateway.sleeps == [2.0]
    assert (usage.model, usage.tokens_in, usage.tokens_out, usage.cost_usd_micros) == ("acme:echo", 1000, 200, 6000)
    (row,) = await usage_rows(env)
    assert (row.provider, row.model, row.outcome, row.cost_usd_micros) == ("acme", "acme:echo", "ok", 6000)
    seen = sys.modules[MODULE].seen
    contexts = [entry[1] for entry in seen if entry[0] in ("adapter", "model")]
    assert contexts and all(c is gateway.adapters.plugin_context for c in contexts)
    context = contexts[0]
    assert (context.config, context.secrets, context.transport) == (gateway.config, secrets, transport)
    assert ("model", context, "acme:echo") in seen
    assert [entry for entry in seen if entry[0] == "request"] == [("request", "gm_turn")] * 2
    # A later call reuses the plugin's model; its requests answer for that call.
    text, _ = await gateway.call(Purpose.gm_prep, MSGS, ctx=CallContext(game_id="gam_1"))
    assert text == "echo" and [entry[0] for entry in seen].count("model") == 1
    assert seen[-1] == ("request", "gm_prep")
