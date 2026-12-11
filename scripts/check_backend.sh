#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root/backend"

if ! command -v uv >/dev/null; then
  echo "Install uv to run the backend checks: https://docs.astral.sh/uv/" >&2
  exit 1
fi
# Ruff and Pyrefly are the versions pinned in pyproject.toml and locked in uv.lock ("Toolchain" in backend/AGENTS.md).
# uv run --locked rejects a stale uv.lock, syncs the project environment (.venv, or $UV_PROJECT_ENVIRONMENT) to it,
# and exports that environment as VIRTUAL_ENV, from which Pyrefly resolves third-party imports.
locked() { uv run --locked "$@"; }

locked ruff format --check .
locked ruff check .

# Select all production sources, including the Alembic revision modules.
sources=()
while IFS= read -r line; do
  sources+=("$line")
done < <(find libs/*/src packages/*/src -type f -name '*.py' | sort)
if (( ${#sources[@]} == 0 )); then
  echo "No backend source files found" >&2
  exit 1
fi
# Completeness: no tracked production module may fall outside the checked set.
missing="$(comm -23 \
  <(git ls-files -- 'packages/*/src/*.py' 'libs/*/src/*.py' | sort) \
  <(printf '%s\n' "${sources[@]}"))"
if [[ -n "$missing" ]]; then
  echo "Tracked source files missing from the Pyrefly set:" >&2
  echo "$missing" >&2
  exit 1
fi
locked pyrefly check --config pyproject.toml "${sources[@]}"
echo "Backend static checks passed (${#sources[@]} Python files across packages and libs;" \
  "$(locked ruff --version), $(locked pyrefly --version))"
