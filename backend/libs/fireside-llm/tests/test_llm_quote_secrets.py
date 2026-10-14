"""AC-LLM-06（报价）与 AC-LLM-07（密钥）。"""

from __future__ import annotations

import logging
import stat
from datetime import timedelta

from fireside_kernel.ids import new_usage_id
from fireside_kernel.redaction import Redactor
from fireside_llm import (
    CallContext,
    LlmConfig,
    Purpose,
    QuoteItem,
    QuotePlan,
    SecretsStore,
    UsageRecord,
    mask,
)
from fireside_llm.config import ModelDefaults, ModelOverride
from fireside_llm.testing import TestProviderControl


async def test_quote_default_then_history(env, make_gateway):  # AC-LLM-06
    cfg = LlmConfig(
        models={
            "test:priced": ModelOverride(provider="test", tier="standard", price_in=1_000_000, price_out=4_000_000)
        },
    )
    gw = make_gateway(cfg)
    gw.router.set_defaults(ModelDefaults(default="test:priced", cheap="test:priced"))
    ctx = CallContext(channel_id="chn_q")
    plan = QuotePlan(items=(QuoteItem(purpose=Purpose.actor_turn, count=3),))
    TestProviderControl.forbid_all_calls()  # 报价零模型调用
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
                    purpose="actor_turn",
                    provider="test",
                    model="test:priced",
                    tokens_in=1000 + i * 100,
                    tokens_out=100,
                    channel_id="chn_q",
                )
            )
        await u.usage.add(
            UsageRecord(
                id=new_usage_id(),
                ts=env.clock.now(),
                purpose="actor_turn",
                provider="test",
                model="test:priced",
                tokens_in=999_999,
                tokens_out=9,
                outcome="failed",
                channel_id="chn_q",
            )
        )
    q2 = await gw.quote(plan, ctx)
    assert q2.basis == "history"
    assert q2.calls[0].est_tokens_in == 1200 and q2.calls[0].est_tokens_out == 100
    q3 = await gw.quote(QuotePlan(items=plan.items, parallel_factor=2), ctx)
    assert q3.total_usd_micros == 2 * q2.total_usd_micros
    q4 = await gw.quote(QuotePlan(items=(QuoteItem(purpose="actor_turn", count=1, est_tokens_in=5000),)), ctx)
    assert q4.calls[0].est_tokens_in == 5000
    # 调用方只估了记忆部分（远低于历史均值）：不得把报价压低
    q5 = await gw.quote(QuotePlan(items=(QuoteItem(purpose="actor_turn", count=1, est_tokens_in=140),)), ctx)
    assert q5.calls[0].est_tokens_in == 1200


async def test_secrets_file_mask_and_redaction(tmp_path, caplog, make_gateway):  # AC-LLM-07
    caplog.set_level(logging.DEBUG)
    store = SecretsStore(tmp_path, env={})
    key = "sk-ant-api03-verysecretvalue-XYZ9"
    gw = make_gateway(LlmConfig(model="test"), secrets=store)
    gw.settings.put({"providers": {"anthropic": {"api_key": key}}})
    path = tmp_path / "secrets.yaml"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    view = {p.name: p for p in gw.settings.get_masked().providers}
    assert view["anthropic"].has_key and view["anthropic"].key_masked == mask(key) == "sk-····XYZ9"
    assert key not in str(gw.settings.get_masked().to_dict())
    assert store.get("anthropic") == key
    path.chmod(0o644)
    assert store.get("anthropic") == key
    assert stat.S_IMODE(path.stat().st_mode) == 0o600  # 自动收紧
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


async def test_cn_provider_env_aliases(tmp_path):
    """fireside-cn-providers 的厂商专属环境变量经 ENV_ALIASES 识别；doubao 走通用 FIRESIDE_PROVIDER_*。"""
    store = SecretsStore(
        tmp_path,
        env={
            "DASHSCOPE_API_KEY": "sk-dashscope-1234",
            "MINIMAX_API_KEY": "sk-minimax-1234",
            "ARK_API_KEY": "sk-ark-1234",
            "FIRESIDE_PROVIDER_DOUBAO_KEY": "sk-doubao-1234",
        },
    )
    assert store.get("dashscope") == "sk-dashscope-1234" and store.source("dashscope") == "env"
    assert store.get("minimax") == "sk-minimax-1234" and store.source("minimax") == "env"
    assert store.get("ark") == "sk-ark-1234" and store.source("ark") == "env"
    assert store.get("doubao") == "sk-doubao-1234" and store.source("doubao") == "env"
