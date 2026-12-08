"""Workspace and provider health checks shared by the HTTP server and the command line."""

from __future__ import annotations

import logging
import os
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fireside.bootstrap.container import Container

logger = logging.getLogger(__name__)


@dataclass
class DoctorCheck:
    name: str
    ok: bool
    detail: str = ""
    fix_hint: str | None = None


#: Suggested remedy for an unavailable agent loop.
_LOOP_FIX = {
    "pydantic_ai": "Configure an API key or use FIRESIDE_MODEL=test",
}


async def _agent_loop_checks(c: Container) -> list[DoctorCheck]:
    """Probe the engines configured globally or on active role templates."""
    from fireside.agents.loops import missing_requirement, probe_loop
    from fireside.models.agents import AGENT_LOOP_KEY, ROLES, AgentLoopSetting, AgentTemplate, template_key

    try:
        stored = await c.repos.settings.get_model(AGENT_LOOP_KEY, AgentLoopSetting)
        used: dict[str, list[str]] = {stored.loop if stored else c.config.agents.loop: ["global"]}
        for role in ROLES:
            template = await c.repos.settings.get_model(template_key(role), AgentTemplate)
            if template is not None and template.loop:
                used.setdefault(template.loop, []).append(role)
    except Exception as exc:  # noqa: BLE001 - Continue the remaining checks if settings cannot be read.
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


async def _document_index_check(c: Container) -> DoctorCheck:
    """Compare the document index with the stored snapshots it is derived from."""
    from fireside.play.service.document_index import DocumentIndexService

    fix = "Run fireside index rebuild"
    try:
        drift = await (await c.load(DocumentIndexService)).drift()
    except Exception as exc:  # noqa: BLE001 - Continue the remaining checks if the index cannot be read.
        logger.warning("doctor: document index unavailable", exc_info=True)
        return DoctorCheck("document_index", False, str(exc), fix)
    if not drift:
        return DoctorCheck("document_index", True, f"indexed snapshots: {drift.current}")
    detail = f"snapshots not indexed: {len(drift.missing)}, stale snapshots: {len(drift.stale)}"
    return DoctorCheck("document_index", False, detail, fix)


async def run_checks(c: Container, *, static_dir: Path | None) -> list[DoctorCheck]:
    """Run every check. The host reports the frontend build directory it serves, if any."""
    out: list[DoctorCheck] = []
    out.append(DoctorCheck("db_writable", c.db.path.exists() and os.access(c.db.path, os.W_OK), str(c.db.path)))
    pending = c.db.pending()
    out.append(
        DoctorCheck(
            "migrations",
            not pending,
            ", ".join(pending) or "up to date",
            "Run fireside db migrate" if pending else None,
        )
    )
    problems = await c.db.integrity_check() if c.db.path.exists() else ["Database does not exist"]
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
                None if has_key else "Configure an API key or use FIRESIDE_MODEL=test",
            )
        )
    if not pending:
        out.extend(await _agent_loop_checks(c))
        out.append(await _document_index_check(c))
    free = shutil.disk_usage(next(path for path in (c.home, *c.home.parents) if path.exists())).free
    out.append(DoctorCheck("disk_free", free >= 500 * 1024 * 1024, f"{free // (1024 * 1024)} MB"))
    try:
        from fireside.media.service.gc import MediaGcService

        gc = await c.load(MediaGcService)
        for ic in await gc.integrity_check(sample=c.config.media.integrity_sample):
            out.append(DoctorCheck(ic.name, ic.status != "fail", ic.detail or f"{ic.count}"))
    except Exception as exc:  # noqa: BLE001
        out.append(DoctorCheck("blobs", False, str(exc)))
    out.append(
        DoctorCheck(
            "static_assets",
            bool(static_dir and (static_dir / "index.html").exists()),
            str(static_dir),
            "Start the frontend with pnpm dev",
        )
    )
    out.append(DoctorCheck("config_valid", True, "ok"))
    for ch in out:
        if not ch.ok:
            logger.warning("doctor check failed: %s (%s)", ch.name, ch.detail)
    return out
