#!/usr/bin/env bash
# Export or check the API contract using the backend virtual environment.
# Usage: backend/scripts/export_contract.sh [--out FILE] [--check]
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
py="$here/../.venv/bin/python"
if [[ ! -x "$py" ]]; then
  echo "Missing backend/.venv. Run uv sync in backend first." >&2
  exit 1
fi
exec "$py" "$here/export_contract.py" "$@"
