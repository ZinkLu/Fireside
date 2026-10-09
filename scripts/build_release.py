"""Build all workspace wheels with the web application inside fireside-server."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build_release(output: Path) -> list[Path]:
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fireside-release-") as directory:
        stage = Path(directory)
        static = stage / "static"
        subprocess.run(["pnpm", "typecheck"], cwd=ROOT / "frontend", check=True)
        subprocess.run(
            ["pnpm", "--filter", "web", "exec", "vite", "build", "--outDir", str(static)],
            cwd=ROOT / "frontend", check=True,
        )
        backend = stage / "backend"
        shutil.copytree(
            ROOT / "backend", backend,
            ignore=shutil.ignore_patterns(
                ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", "build", "dist", "packages", ".env*",
                ".data",  # 本地运行数据，不进发布包（其中可能有悬空符号链接）
            ),
        )
        shutil.copytree(static, backend / "libs/fireside-server/src/fireside_server/static", dirs_exist_ok=True)
        subprocess.run(
            ["uv", "build", "--all-packages", "--wheel", "--out-dir", str(output), "--no-create-gitignore"],
            cwd=backend, check=True,
        )
    return sorted(output.glob("*.whl"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="Directory for distributable wheels")
    args = parser.parse_args()
    for wheel in build_release(args.out):
        print(wheel)


if __name__ == "__main__":
    main()
