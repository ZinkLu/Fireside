#!/usr/bin/env bash
# 重新生成随发行版附带的 models.dev 模型资料快照：
# backend/libs/fireside-llm/src/fireside_llm/models/models_dev.json（只收 SNAPSHOT_PROVIDERS 里的提供方）。
# 发版前跑一次，审阅差异后提交。自动定位 backend/.venv；会联网访问 https://models.dev/api.json。
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root/backend"

if [[ ! -x .venv/bin/python ]]; then
  echo "缺 backend/.venv——先在 backend/ 下 uv sync --extra pdf-import" >&2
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
