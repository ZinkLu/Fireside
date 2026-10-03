"""配置加载：Dynaconf + 多个 YAML 文件 + Pydantic 模型。

分层（后者覆盖前者，嵌套字典按键合并）：

1. 各 Pydantic 模型字段的缺省值；
2. YAML 文件，按给定顺序依次合并：
   - 显式传入 ``paths``，或环境变量 ``FIRESIDE_CONFIG``（以 ``,`` 或 ``os.pathsep`` 分隔）；
   - 否则：``$FIRESIDE_HOME/config.yaml`` → ``$FIRESIDE_HOME/config.d/*.yaml`` → ``./config/*.yaml``；
   - 目录内的 ``*.yaml`` / ``*.yml`` 按文件名排序（例如 ``00-base.yaml`` < ``10-local.yaml``）；
3. 环境变量 ``FIRESIDE_<SECTION>__<KEY>``（双下划线表示嵌套，如 ``FIRESIDE_SERVER__PORT=9000``）。

各包在自己的 ``config.py`` 里定义本包配置段的 Pydantic 模型；根模型由组合根（server）汇总。
"""

from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any, TypeVar, overload

from dynaconf import Dynaconf
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from fireside_kernel.errors import ValidationError

logger = logging.getLogger(__name__)

ENVVAR_PREFIX = "FIRESIDE"
M = TypeVar("M", bound=BaseModel)

_YAML_SUFFIXES = (".yaml", ".yml")
# Dynaconf 会把构造参数也放进 to_dict()，这些不是业务配置
_DYNACONF_OPTION_KEYS = frozenset({"load_dotenv", "environments", "merge_enabled", "envvar_prefix", "settings_files"})


def fireside_home(home: str | Path | None = None) -> Path:
    """数据目录：显式参数 > ``$FIRESIDE_HOME`` > ``~/.fireside``。"""
    if home is not None:
        return Path(home).expanduser()
    env = os.environ.get("FIRESIDE_HOME")
    return Path(env).expanduser() if env else Path.home() / ".fireside"


def _expand(path: Path) -> list[Path]:
    if path.is_dir():
        files = sorted(p for p in path.iterdir() if p.is_file() and p.suffix in _YAML_SUFFIXES)
        logger.debug("config dir %s contributes %d file(s)", path, len(files))
        return files
    if path.is_file():
        return [path]
    logger.debug("config path %s does not exist, skipped", path)
    return []


def collect_config_files(paths: Sequence[str | Path] | None = None, *, home: str | Path | None = None) -> list[Path]:
    """确定参与合并的 YAML 文件列表（顺序即覆盖顺序）。"""
    if paths is None:
        env = os.environ.get(f"{ENVVAR_PREFIX}_CONFIG")
        if env:
            raw = [p for chunk in env.split(",") for p in chunk.split(os.pathsep)]
            paths = [p.strip() for p in raw if p.strip()]
            logger.info("config paths taken from %s_CONFIG: %s", ENVVAR_PREFIX, paths)
    if paths is not None:
        candidates = [Path(p).expanduser() for p in paths]
    else:
        h = fireside_home(home)
        candidates = [h / "config.yaml", h / "config.d", Path.cwd() / "config"]
    files: list[Path] = []
    for c in candidates:
        for f in _expand(c):
            if f not in files:
                files.append(f)
    return files


def load_config_dict(
    paths: Sequence[str | Path] | None = None,
    *,
    home: str | Path | None = None,
    envvar_prefix: str = ENVVAR_PREFIX,
) -> dict[str, Any]:
    """用 Dynaconf 合并 YAML 与环境变量，返回小写顶层键的字典。"""
    files = collect_config_files(paths, home=home)
    logger.info("loading configuration from %s", [str(f) for f in files] or "env vars and defaults only")
    try:
        conf = Dynaconf(
            envvar_prefix=envvar_prefix,
            settings_files=[str(f) for f in files],
            merge_enabled=True,
            environments=False,
            load_dotenv=False,
        )
        raw = conf.to_dict()
    except Exception as exc:  # noqa: BLE001 - 语法错误等统一转成 E_VALIDATION，便于 doctor 定位
        logger.exception("configuration files could not be parsed")
        raise ValidationError(f"配置文件无法解析：{exc}", {"files": [str(f) for f in files]}) from exc
    data = {str(k).lower(): _lower_env_keys(v) for k, v in raw.items() if str(k).lower() not in _DYNACONF_OPTION_KEYS}
    logger.debug("configuration sections loaded: %s", sorted(data))
    return data


def load_config(
    model: type[M],
    paths: Sequence[str | Path] | None = None,
    *,
    home: str | Path | None = None,
    overrides: dict[str, Any] | None = None,
) -> M:
    """加载并校验为 ``model``。``overrides`` 在最后深度合并（测试与 CLI 参数用）。"""
    data = load_config_dict(paths, home=home)
    if overrides:
        data = deep_merge(data, overrides)
    try:
        cfg = model.model_validate(data)
    except PydanticValidationError as exc:
        errors = [{"key": ".".join(str(x) for x in e["loc"]), "message": e["msg"]} for e in exc.errors()]
        logger.error("configuration validation failed: %s", errors)
        raise ValidationError("配置不合法", {"errors": errors}) from exc
    logger.info("configuration validated as %s", model.__name__)
    return cfg


@overload
def _lower_env_keys(value: dict[str, Any]) -> dict[str, Any]: ...
@overload
def _lower_env_keys(value: object) -> object: ...
def _lower_env_keys(value: object) -> object:
    """环境变量引入的新嵌套键会是全大写（如 FIRESIDE_SERVER__DEBUG → DEBUG）；配置键约定小写。"""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            key = k.lower() if isinstance(k, str) and k.isupper() else k
            lowered = _lower_env_keys(v)
            if key in out and isinstance(out[key], dict) and isinstance(lowered, dict):
                out[key] = deep_merge(out[key], lowered)
            else:
                out[key] = lowered
        return out
    if isinstance(value, list):
        return [_lower_env_keys(v) for v in value]
    return value


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out
