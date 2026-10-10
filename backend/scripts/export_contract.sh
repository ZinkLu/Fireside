#!/usr/bin/env bash
# OpenAPI 契约导出/校验（pnpm gen:api / check:api 的后端半段）：定位 backend venv 后执行同名 Python。
# 用法：backend/scripts/export_contract.sh [--out <文件>] [--check]
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
py="$here/../.venv/bin/python"
if [[ ! -x "$py" ]]; then
  echo "缺 backend/.venv——先在 backend/ 下 uv sync --extra pdf-import" >&2
  exit 1
fi
exec "$py" "$here/export_contract.py" "$@"
