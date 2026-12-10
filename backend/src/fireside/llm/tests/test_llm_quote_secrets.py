"""Provider credentials and usage estimates."""

from __future__ import annotations

import logging
import stat
from datetime import timedelta

from fireside.models.ids import new_usage_id
from fireside_kernel.redaction import Redactor
from fireside.models.llm import CallContext, Purpose, QuoteItem, QuotePlan, UsageRecord
from fireside.llm.config import LlmConfig, ModelConfig, ModelDefaults
from fireside.llm.secrets import SecretsStore, mask
from fireside.llm.testing import TestProviderControl


async def test_quote_default_then_history(env, make_gateway):
    cfg = LlmConfig(
        models={
            "test:priced": ModelConfig(
                provider="test", model="priced", tier="standard", price_in=1_000_000, price_out=4_000_000
            )
        },
        slots=ModelDefaults(default="test:priced", cheap="test:priced"),
    )
    gw = make_gateway(cfg)
    ctx = CallContext(game_id="gam_q")
    plan = QuotePlan(items=(QuoteItem(purpose=Purpose.seat_turn, count=3),))
    TestProviderControl.forbid_all_calls()
    q = await gw.quote(plan, ctx)
    assert q.basis == "default"
    assert q.calls[0].est_tokens_in == 4000 and q.calls[0].est_tokens_out == 300
    assert q.total_usd_micros == 3 * (4000 + 300 * 4)
    TestProviderControl.allow_all()
    async with env.write() as u:
        for i in range(5):
            await u.usage.add(
                UsageRecord(
                    id=new_usage_id(),
                    ts=env.clock.now() + timedelta(seconds=i),
                    purpose="seat_turn",
                    provider="test",
                    model="test:priced",
                    tokens_in=1000 + i * 100,
                    tokens_out=100,
                    game_id="gam_q",
                )
            )
        await u.usage.add(
            UsageRecord(
                id=new_usage_id(),
                ts=env.clock.now(),
                purpose="seat_turn",
                provider="test",
                model="test:priced",
                tokens_in=999_999,
                tokens_out=9,
                outcome="failed",
                game_id="gam_q",
            )
        )
    q2 = await gw.quote(plan, ctx)
    assert q2.basis == "history"
    assert q2.calls[0].est_tokens_in == 1200 and q2.calls[0].est_tokens_out == 100
    q3 = await gw.quote(QuotePlan(items=plan.items, parallel_factor=2), ctx)
    assert q3.total_usd_micros == 2 * q2.total_usd_micros
    q4 = await gw.quote(QuotePlan(items=(QuoteItem(purpose="seat_turn", count=1, est_tokens_in=5000),)), ctx)
    assert q4.calls[0].est_tokens_in == 5000
    q5 = await gw.quote(QuotePlan(items=(QuoteItem(purpose="seat_turn", count=1, est_tokens_in=140),)), ctx)
    assert q5.calls[0].est_tokens_in == 1200


async def test_secrets_file_mask_and_redaction(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    store = SecretsStore(tmp_path, env={})
    key = "sk-ant-api03-verysecretvalue-XYZ9"
    store.set("anthropic", key)
    path = tmp_path / "secrets.yaml"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert store.has("anthropic") and store.masked("anthropic") == mask(key) == "sk-····XYZ9"
    assert store.get("anthropic") == key
    path.chmod(0o644)
    assert store.get("anthropic") == key
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    logging.getLogger("x").info("leak? %s", Redactor.redact(f"token={key}"))
    assert key not in caplog.text
    assert mask("short") == "····" and mask("") == ""


async def test_secrets_env_priority(tmp_path):
    store = SecretsStore(
        tmp_path, env={"ANTHROPIC_API_KEY": "sk-from-env-1234", "FIRESIDE_PROVIDER_OLLAMA_KEY": "olk-12345678"}
    )
    store.set("anthropic", "sk-from-file-5678")
    assert store.get("anthropic") == "sk-from-env-1234" and store.source("anthropic") == "env"
    assert store.get("ollama") == "olk-12345678"
    assert store.delete("anthropic") and store.get("anthropic") == "sk-from-env-1234"


async def test_provider_env_keys(tmp_path):
    store = SecretsStore(
        tmp_path, env={"OPENROUTER_API_KEY": "sk-or-1234", "FIRESIDE_PROVIDER_DEEPSEEK_KEY": "sk-deepseek-1234"}
    )
    assert store.get("openrouter") == "sk-or-1234" and store.source("openrouter") == "env"
    assert store.get("deepseek") == "sk-deepseek-1234" and store.source("deepseek") == "env"
