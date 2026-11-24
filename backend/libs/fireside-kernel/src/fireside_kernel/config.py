"""Layered YAML and environment configuration."""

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
# Dynaconf exposes its constructor options alongside application settings.
_DYNACONF_OPTION_KEYS = frozenset({"load_dotenv", "environments", "merge_enabled", "envvar_prefix", "settings_files"})


def fireside_home(home: str | Path | None = None) -> Path:
    """Locate the application's data directory."""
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
    """Collect configuration files in precedence order."""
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


def _parse_error_location(exc: BaseException) -> dict[str, object]:
    """Extract the error position without including configuration values."""
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        mark = getattr(cur, "problem_mark", None) or getattr(cur, "context_mark", None)
        if mark is not None:
            loc: dict[str, object] = {}
            if getattr(mark, "name", None):
                loc["file"] = mark.name
            line = getattr(mark, "line", None)
            if line is not None:
                loc["line"] = line + 1
            column = getattr(mark, "column", None)
            if column is not None:
                loc["column"] = column + 1
            return loc
        cur = cur.__cause__ or cur.__context__
    return {}


def load_config_dict(
    paths: Sequence[str | Path] | None = None,
    *,
    home: str | Path | None = None,
    envvar_prefix: str = ENVVAR_PREFIX,
) -> dict[str, Any]:
    """Merge the configuration sources into plain data."""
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
    except Exception as exc:  # noqa: BLE001 - Expose parse errors as validation errors in diagnostics.
        # YAML exceptions may include entire source lines containing credentials.
        location = _parse_error_location(exc)
        logger.error("configuration files could not be parsed (%s) %s", type(exc).__name__, location)
        raise ValidationError(
            "Invalid YAML syntax. See details for the location.",
            {"files": [str(f) for f in files], **location},
        ) from exc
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
    """Validate the merged configuration against the requested schema."""
    data = load_config_dict(paths, home=home)
    if overrides:
        data = deep_merge(data, overrides)
    try:
        cfg = model.model_validate(data)
    except PydanticValidationError as exc:
        errors = [{"key": ".".join(str(x) for x in e["loc"]), "message": e["msg"]} for e in exc.errors()]
        logger.error("configuration validation failed: %s", errors)
        raise ValidationError("Invalid configuration", {"errors": errors}) from exc
    logger.info("configuration validated as %s", model.__name__)
    return cfg


@overload
def _lower_env_keys(value: dict[str, Any]) -> dict[str, Any]: ...
@overload
def _lower_env_keys(value: object) -> object: ...
def _lower_env_keys(value: object) -> object:
    """Normalize environment-derived mapping keys."""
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
