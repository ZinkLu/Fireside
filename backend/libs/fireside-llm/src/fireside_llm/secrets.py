"""密钥管理（02-llm.md §4.9）：``$FIRESIDE_HOME/secrets.yaml``（0600）+ 环境变量；``mask()``；登记脱敏。"""

from __future__ import annotations

import logging
import os
import re
import stat
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import override

import yaml
from fireside_kernel.redaction import Redactor

logger = logging.getLogger(__name__)

SECRETS_FILE = "secrets.yaml"
MASK_DOTS = "····"

# 提供方名 → 识别的环境变量（优先于文件）。mediagen 的提供方也登记在这里，SecretsStore 共用。
ENV_ALIASES: dict[str, tuple[str, ...]] = {
    "anthropic": ("ANTHROPIC_API_KEY",),
    "openai": ("OPENAI_API_KEY",),
    "openrouter": ("OPENROUTER_API_KEY",),
    "gemini": ("GEMINI_API_KEY",),  # 运行引擎 Antigravity（Gemini API）
    "stability": ("STABILITY_API_KEY",),
    "replicate": ("REPLICATE_API_TOKEN",),
    "elevenlabs": ("ELEVENLABS_API_KEY",),
    # fireside-cn-providers 插件（doubao 走通用 FIRESIDE_PROVIDER_DOUBAO_KEY，无需别名）
    "dashscope": ("DASHSCOPE_API_KEY",),
    "minimax": ("MINIMAX_API_KEY",),
    "ark": ("ARK_API_KEY",),
}


def mask(key: str | None) -> str:
    """``key[:3] + "····" + key[-4:]``；长度 < 8 全掩；空 → 空串。"""
    if not key:
        return ""
    if len(key) < 8:
        return MASK_DOTS
    return key[:3] + MASK_DOTS + key[-4:]


def env_var_for(name: str) -> str:
    return "FIRESIDE_PROVIDER_" + re.sub(r"[^A-Za-z0-9]", "_", name).upper() + "_KEY"


class SecretsStore:
    """读：环境变量优先，其次 secrets.yaml 的 ``providers:`` 段。写：只写文件（0600）。

    每次读到的密钥都登记到 ``Redactor``，日志与错误 details 中不会出现明文（AC-LLM-07）。
    """

    persistent = True  # ``home`` 是真实的数据目录（网关的缓存文件也放这里）

    def __init__(self, home: str | Path | None = None, *, env: Mapping[str, str] | None = None) -> None:
        if home is None:
            from fireside_kernel.config import fireside_home

            home = fireside_home()
        self.home = Path(home).expanduser()
        self.path = self.home / SECRETS_FILE
        self._env = env if env is not None else os.environ
        self._lock = threading.Lock()

    # ------------------------------------------------------------ 文件
    def _read_file(self) -> dict[str, str]:
        if not self.path.exists():
            return {}
        try:
            mode = stat.S_IMODE(self.path.stat().st_mode)
            if mode & 0o077:
                logger.warning("secrets file %s has permissive mode %o; tightening to 0600", self.path, mode)
                os.chmod(self.path, 0o600)
        except OSError:
            logger.exception("could not check permissions of %s", self.path)
        try:
            data = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            logger.exception("secrets file %s could not be read", self.path)
            return {}
        providers = data.get("providers") if isinstance(data, dict) else None
        if not isinstance(providers, dict):
            return {}
        out = {str(k): str(v) for k, v in providers.items() if v}
        for v in out.values():
            Redactor.register(v)
        return out

    def _write_file(self, providers: Mapping[str, str]) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".yaml.tmp")
        text = yaml.safe_dump({"providers": dict(sorted(providers.items()))}, allow_unicode=True, sort_keys=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
            os.chmod(self.path, 0o600)
        finally:
            if tmp.exists():
                tmp.unlink()
        logger.info("secrets file written: %s (%d provider key(s))", self.path, len(providers))

    # ------------------------------------------------------------ API
    def env_names(self, name: str) -> tuple[str, ...]:
        return (*ENV_ALIASES.get(name, ()), env_var_for(name))

    def source(self, name: str) -> str | None:
        """``env`` | ``file`` | None。"""
        for var in self.env_names(name):
            if self._env.get(var):
                return "env"
        with self._lock:
            return "file" if name in self._read_file() else None

    def get(self, name: str) -> str | None:
        for var in self.env_names(name):
            value = self._env.get(var)
            if value:
                Redactor.register(value)
                logger.debug("secret for provider %s taken from env %s", name, var)
                return value
        with self._lock:
            value = self._read_file().get(name)
        if value:
            logger.debug("secret for provider %s taken from %s", name, self.path)
        return value

    def has(self, name: str) -> bool:
        return bool(self.get(name))

    def set(self, name: str, value: str) -> None:
        if not value:
            raise ValueError("empty secret")
        Redactor.register(value)
        with self._lock:
            providers = self._read_file()
            providers[name] = value
            self._write_file(providers)
        logger.info("secret for provider %s stored (%s)", name, mask(value))

    def delete(self, name: str) -> bool:
        with self._lock:
            providers = self._read_file()
            if name not in providers:
                return False
            del providers[name]
            self._write_file(providers)
        logger.info("secret for provider %s removed", name)
        return True

    def names(self) -> list[str]:
        with self._lock:
            names = set(self._read_file())
        for name in ENV_ALIASES:
            if any(self._env.get(v) for v in self.env_names(name)):
                names.add(name)
        return sorted(names)

    def masked(self, name: str) -> str:
        return mask(self.get(name))


class InMemorySecretsStore(SecretsStore):
    """测试 / 无文件环境用：只在内存里保存。"""

    persistent = False

    def __init__(self, values: Mapping[str, str] | None = None, *, env: Mapping[str, str] | None = None) -> None:
        self.home = Path(".")
        self.path = Path("<memory>")
        self._env = env if env is not None else {}
        self._lock = threading.Lock()
        self._values: dict[str, str] = dict(values or {})
        for v in self._values.values():
            Redactor.register(v)

    @override
    def _read_file(self) -> dict[str, str]:
        return dict(self._values)

    @override
    def _write_file(self, providers: Mapping[str, str]) -> None:
        self._values = dict(providers)
