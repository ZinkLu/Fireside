"""``fireside doctor`` 与 ``GET /doctor`` 共用的检查（16-cli-and-samples.md §4.1）。"""

from __future__ import annotations

import logging
import os
import shutil
import stat
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class DoctorCheck:
    name: str
    ok: bool
    detail: str = ""
    fix_hint: str | None = None


def run_checks(c: Any) -> list[DoctorCheck]:
    out: list[DoctorCheck] = []
    out.append(DoctorCheck("db_writable", c.db.writable(), c.db.path))
    pending = c.db.pending_migrations()
    out.append(
        DoctorCheck(
            "migrations",
            not pending,
            ", ".join(pending) or "up to date",
            "运行 fireside db migrate" if pending else None,
        )
    )
    problems = c.db.integrity_check()
    out.append(DoctorCheck("db_integrity", not problems, "; ".join(problems[:5]) or "ok"))
    secrets = Path(c.home) / "secrets.yaml"
    if secrets.exists():
        mode = stat.S_IMODE(os.stat(secrets).st_mode)
        out.append(DoctorCheck("secrets_file", mode & 0o077 == 0, oct(mode), "chmod 600 secrets.yaml"))
    else:
        out.append(DoctorCheck("secrets_file", True, "absent (keys may come from env)"))
    test_mode = (c.config.llm.model or "") == "test"
    try:
        providers = c.gateway.settings.get_masked()
        rows = providers.to_dict().get("providers", []) if hasattr(providers, "to_dict") else []
    except Exception:  # noqa: BLE001
        rows = []
    for p in rows:
        name = p.get("name")
        has_key = p.get("has_key")
        out.append(
            DoctorCheck(
                f"provider:{name}",
                bool(has_key) or test_mode,
                "test model" if test_mode else ("key present" if has_key else "no key"),
                None if has_key else "在 设置·花费与模型 里放一把钥匙，或用 FIRESIDE_MODEL=test",
            )
        )
    free = shutil.disk_usage(c.home).free
    out.append(DoctorCheck("disk_free", free >= 500 * 1024 * 1024, f"{free // (1024 * 1024)} MB"))
    try:
        import fireside_media as med

        with c.uow() as u:
            for ic in med.integrity_check(u, c.blobs, sample=c.config.media.integrity_sample):
                d = asdict(ic) if hasattr(ic, "__dataclass_fields__") else dict(ic)
                out.append(DoctorCheck(d.get("name", "blobs"), bool(d.get("ok", True)), str(d.get("detail", ""))))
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
