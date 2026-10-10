"""Run backend checks, explicitly including editable workspace source files."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"


def main() -> None:
    # 与 backend/pyproject.toml 的 [tool.pyrefly].project-excludes 保持一致：
    # 显式传文件会绕过 project-excludes，vendored 冻结契约在这里再排除一次。
    excluded = {"bench_continuity.py"}
    sources = sorted(
        str(path.relative_to(BACKEND))
        for path in (BACKEND / "libs").glob("*/src/**/*.py")
        if not {"migrations", "versions", "__pycache__"}.intersection(path.parts)
        and path.name not in excluded
    )
    if not sources:
        raise SystemExit("No backend source files found")
    with tempfile.TemporaryDirectory(prefix="fireside-checks-") as directory:
        env = {**os.environ, "RUFF_CACHE_DIR": directory, "PYTHONDONTWRITEBYTECODE": "1"}
        for command in (
            [".venv/bin/ruff", "format", "--check", "libs", "tests", "scripts", "src"],
            [".venv/bin/ruff", "check", "libs", "tests", "scripts", "src"],
            [".venv/bin/pyrefly", "check", "--config", "pyproject.toml", *sources],
        ):
            subprocess.run(command, cwd=BACKEND, env=env, check=True)


if __name__ == "__main__":
    main()
