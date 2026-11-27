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

# Pyrefly checks every production module: business code under src/ and the libraries under libs/*/src/.
# Unit tests and Alembic revisions are excluded, as in [tool.pyrefly] project-excludes.
excluded='/(tests|migrations|versions|__pycache__)/'
sources=()
while IFS= read -r line; do
  [[ -n "$line" ]] && sources+=("$line")
done < <(
  find src libs -type f -name '*.py' \( -path 'src/*' -o -path 'libs/*/src/*' \) \
    | grep -v -E "$excluded" \
    | sort
)
if (( ${#sources[@]} == 0 )); then
  echo "No backend source files found" >&2
  exit 1
fi
# Completeness: no tracked production module may fall outside the checked set.
missing="$(comm -23 \
  <(git ls-files -- 'src/*.py' 'libs/*/src/*.py' | grep -v -E "$excluded" | sort) \
  <(printf '%s\n' "${sources[@]}"))"
if [[ -n "$missing" ]]; then
  echo "Tracked source files missing from the Pyrefly set:" >&2
  echo "$missing" >&2
  exit 1
fi
locked pyrefly check --config pyproject.toml "${sources[@]}"
echo "Backend static checks passed (${#sources[@]} Python files across src and libs;" \
  "$(locked ruff --version), $(locked pyrefly --version))"
