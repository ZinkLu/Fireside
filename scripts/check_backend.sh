#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root/backend"

if [[ ! -x .venv/bin/ruff || ! -x .venv/bin/pyrefly ]]; then
  echo "Run uv sync in backend/ to install the checks" >&2
  exit 1
fi

.venv/bin/ruff format --check libs tests scripts src
.venv/bin/ruff check libs tests scripts src

sources=()
while IFS= read -r line; do
  [[ -n "$line" ]] && sources+=("$line")
done < <(
  find libs -type f -name '*.py' -path '*/src/*' \
    | grep -v -E '/(migrations|versions|__pycache__)/' \
    | sort
)
if (( ${#sources[@]} == 0 )); then
  echo "No backend source files found" >&2
  exit 1
fi
.venv/bin/pyrefly check --config pyproject.toml "${sources[@]}"
echo "Backend static checks passed (${#sources[@]} Python files)"
