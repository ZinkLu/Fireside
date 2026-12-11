"""Provider credentials and redaction."""

from __future__ import annotations

import logging
import stat

from fireside_kernel.redaction import Redactor

from fireside.llm.secrets import SecretsStore, mask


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
