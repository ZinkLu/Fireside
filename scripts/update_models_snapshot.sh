#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root/backend"

if [[ ! -x .venv/bin/python ]]; then
  echo "Run uv sync in backend/ to install Python dependencies" >&2
  exit 1
fi

.venv/bin/python -I - <<'PY'
import logging
from datetime import UTC, datetime

from fireside_llm.models.models_dev import write_snapshot

logging.basicConfig(level=logging.INFO, format="%(message)s")
data = write_snapshot(now=datetime.now(UTC).replace(microsecond=0))
for pid, provider in sorted(data.providers.items()):
    logging.info("  %-16s %4d", pid, len(provider.models))
PY
