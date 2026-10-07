"""Run backend checks, explicitly including editable workspace source files."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"


def main() -> None:
    sources = sorted(
        str(path.relative_to(BACKEND))
        for path in (BACKEND / "libs").glob("*/src/**/*.py")
        if not {"migrations", "versions", "__pycache__"}.intersection(path.parts)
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
