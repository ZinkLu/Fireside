#!/usr/bin/env bash
# 后端全量静态检查（与 prek run pyrefly-backend --all-files 等价）：
# ruff format --check + ruff check + pyrefly（显式文件列表，避开单文件模式的解析差异）。
# 自动定位 backend/.venv；vendored 冻结契约 bench_continuity.py 与 tests/migrations 按约定排除。
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root/backend"

if [[ ! -x .venv/bin/ruff || ! -x .venv/bin/pyrefly ]]; then
  echo "缺 backend/.venv（或其中工具）——先在 backend/ 下 uv sync --extra pdf-import" >&2
  exit 1
fi

.venv/bin/ruff format --check libs tests scripts src
.venv/bin/ruff check libs tests scripts src

# macOS 自带 bash 3.2：不用 mapfile，逐行读进数组。
sources=()
while IFS= read -r line; do
  [[ -n "$line" ]] && sources+=("$line")
done < <(
  find libs -type f -name '*.py' -path '*/src/*' \
    | grep -v -E '/(migrations|versions|__pycache__)/' \
    | grep -v -E '(^|/)bench_continuity\.py$' \
    | sort
)
if (( ${#sources[@]} == 0 )); then
  echo "没有找到后端源文件（libs/*/src/**/*.py）" >&2
  exit 1
fi
.venv/bin/pyrefly check --config pyproject.toml "${sources[@]}"
echo "后端静态检查全部通过（ruff format/check + pyrefly，${#sources[@]} 个文件）"
