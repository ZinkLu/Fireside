"""``fireside doctor`` 与 ``GET /doctor`` 共用的检查（16-cli-and-samples.md §4.1）。"""

from __future__ import annotations

import logging
import os
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fireside_server.container import Container

logger = logging.getLogger(__name__)


@dataclass
class DoctorCheck:
    name: str
    ok: bool
    detail: str = ""
    fix_hint: str | None = None


#: 运行引擎跑不起来时的修复提示（未安装另有提示）。
_LOOP_FIX = {
    "pydantic_ai": "在 设置 · 模型服务 里配置 API 密钥，或用 FIRESIDE_MODEL=test",
    "claude_sdk": "在终端运行 claude 完成登录，或配置 Anthropic API 密钥；也可在 设置 · Agent 换回内置引擎",
    "codex": "在终端运行 codex login，或配置 OpenAI API 密钥；也可在 设置 · Agent 换回内置引擎",
    "kimi_code": "在终端运行 kimi login（需要 Kimi Code 2.x）；也可在 设置 · Agent 换回内置引擎",
    "opencode": "在终端运行 opencode auth login 存一把 API 密钥（需要 OpenCode 2.x）；也可在 设置 · Agent 换回内置引擎",
    "antigravity": "设置环境变量 GEMINI_API_KEY，或写进 secrets.yaml 的 gemini 项；也可在 设置 · Agent 换回内置引擎",
}


async def _agent_loop_checks(c: Container) -> list[DoctorCheck]:
    """在用的运行引擎能不能跑：全局引擎（设置页存过的优先于配置文件）+ 角色模板里单独指定的；没在用的不查。"""
    from fireside_agents.loops import missing_requirement, probe_loop
    from fireside_agents.model import ROLES, TOOLLESS_ROLES, AgentTemplate, template_key

    from fireside_server.routers.agents import AGENT_LOOP_KEY, AgentLoopSetting

    try:
        stored = await c.repos.settings.get_model(AGENT_LOOP_KEY, AgentLoopSetting)
        used: dict[str, list[str]] = {stored.loop if stored else c.config.agents.loop: ["global"]}
        for role in ROLES:
            if role in TOOLLESS_ROLES:  # 创作助手不经运行引擎
                continue
            template = await c.repos.settings.get_model(template_key(role), AgentTemplate)
            if template is not None and template.loop:
                used.setdefault(template.loop, []).append(role)
    except Exception as exc:  # noqa: BLE001 - 读不到设置也要把其余检查跑完
        logger.warning("doctor: agent loop settings unavailable", exc_info=True)
        return [DoctorCheck("agent_loop", False, str(exc))]
    out: list[DoctorCheck] = []
    for name, users in used.items():
        status = await probe_loop(name, c.gateway)
        hint = _LOOP_FIX[name] if status.installed else (missing_requirement(name) or _LOOP_FIX[name])
        out.append(
            DoctorCheck(
                f"agent_loop:{name}",
                status.ready is True,
                f"used by {', '.join(users)} · {status.detail}",
                None if status.ready else hint,
            )
        )
    return out


async def run_checks(c: Container) -> list[DoctorCheck]:
    out: list[DoctorCheck] = []
    out.append(DoctorCheck("db_writable", await c.db.writable(), str(c.db.path)))
    pending = c.db.pending()
    out.append(
        DoctorCheck(
            "migrations",
            not pending,
            ", ".join(pending) or "up to date",
            "运行 fireside db migrate" if pending else None,
        )
    )
    problems = await c.db.integrity_check()
    out.append(DoctorCheck("db_integrity", not problems, "; ".join(problems[:5]) or "ok"))
    secrets = Path(c.home) / "secrets.yaml"
    if secrets.exists():
        mode = stat.S_IMODE(os.stat(secrets).st_mode)
        out.append(DoctorCheck("secrets_file", mode & 0o077 == 0, oct(mode), "chmod 600 secrets.yaml"))
    else:
        out.append(DoctorCheck("secrets_file", True, "absent (keys may come from env)"))
    test_mode = (c.config.llm.model or "") == "test"
    try:
        providers = c.gateway.settings.get_masked().providers
    except Exception:  # noqa: BLE001
        logger.warning("doctor: provider settings unavailable", exc_info=True)
        providers = ()
    for p in providers:
        has_key = p.has_key
        out.append(
            DoctorCheck(
                f"provider:{p.name}",
                has_key or test_mode,
                "test model" if test_mode else ("key present" if has_key else "no key"),
                None if has_key else "在 设置 · 模型服务 里配置 API 密钥，或用 FIRESIDE_MODEL=test",
            )
        )
    out.extend(await _agent_loop_checks(c))
    free = shutil.disk_usage(c.home).free
    out.append(DoctorCheck("disk_free", free >= 500 * 1024 * 1024, f"{free // (1024 * 1024)} MB"))
    try:
        from fireside_media.application import MediaGcService

        gc = await c.load(MediaGcService)
        for ic in await gc.integrity_check(sample=c.config.media.integrity_sample):
            out.append(DoctorCheck(ic.name, ic.status != "fail", ic.detail or f"{ic.count}"))
    except Exception as exc:  # noqa: BLE001
        out.append(DoctorCheck("blobs", False, str(exc)))
    static = c.static_dir
    out.append(
        DoctorCheck(
            "static_assets",
            bool(static and (Path(static) / "index.html").exists()),
            str(static),
            "前端由 Vite 独立运行：pnpm dev",
        )
    )
    out.append(DoctorCheck("config_valid", True, "ok"))
    for ch in out:
        if not ch.ok:
            logger.warning("doctor check failed: %s (%s)", ch.name, ch.detail)
    return out
