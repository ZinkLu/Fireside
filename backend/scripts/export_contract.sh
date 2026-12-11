#!/usr/bin/env bash
# Export or check the API contract using the locked workspace.
# Usage: backend/scripts/export_contract.sh [--out FILE] [--check]
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
exec uv run --project "$here/.." --locked python "$here/export_contract.py" "$@"
