#!/usr/bin/env bash
# 一键开发环境：离线测试模型起后端（:8000）+ Vite 前端（:5173，/api 代理到后端）。
# 缺依赖（backend/.venv、frontend/node_modules）时先自动补齐；Ctrl-C 两个进程一起退出。
# 数据目录读 FIRESIDE_HOME（如 FIRESIDE_HOME=<演示数据目录> scripts/dev.sh 加载已有数据）；不设则用 ~/.fireside。
set -euo pipefail
set -m  # 后台任务各占一个进程组：清理时一发组信号杀掉整组（uv→python、pnpm→vite→esbuild 全链，含动态重启的子进程）

root="$(cd "$(dirname "$0")/.." && pwd)"

if [[ -n "${FIRESIDE_HOME:-}" ]]; then
  # 后端在 backend/ 下启动：相对路径先按调用处解析成绝对路径。指定的目录必须已存在，免得拼错路径时悄悄建一个空库。
  if ! home="$(cd "$FIRESIDE_HOME" 2>/dev/null && pwd)"; then
    echo "==> FIRESIDE_HOME 指向的目录不存在：$FIRESIDE_HOME（新数据目录请先 mkdir -p）" >&2
    exit 1
  fi
  export FIRESIDE_HOME="$home"
  echo "==> 数据目录（FIRESIDE_HOME）：$FIRESIDE_HOME"
else
  echo "==> 数据目录：未设置 FIRESIDE_HOME，使用缺省 ~/.fireside（不存在时自动新建空库）"
  echo "    已有演示数据时用 FIRESIDE_HOME=<演示数据目录> scripts/dev.sh 加载"
fi

if [[ ! -x "$root/backend/.venv/bin/python" ]]; then
  echo "==> backend/.venv 缺失，先 uv sync --extra pdf-import"
  (cd "$root/backend" && uv sync --extra pdf-import)
fi
if [[ ! -d "$root/frontend/node_modules" ]]; then
  echo "==> frontend 依赖缺失，先 pnpm install"
  (cd "$root/frontend" && pnpm install)
fi

backend_pid=""
frontend_pid=""

cleanup() {
  # 负 PID = 整个进程组（set -m 保证后台任务独占一组），覆盖组内所有后代与后续重启的子进程。
  for pid in "$backend_pid" "$frontend_pid"; do
    if [[ -n "$pid" ]]; then
      kill -- -"$pid" 2>/dev/null || true
      kill "$pid" 2>/dev/null || true
    fi
  done
}
trap 'exit 130' INT
trap 'exit 143' TERM
trap cleanup EXIT

echo "==> 后端：FIRESIDE_MODEL=test fireside serve --dev :8000"
# exec 让后台 PID 直接落在服务进程上（uv run 会 exec 成 python），清理时信号才能到达本体。
(cd "$root/backend" && exec env FIRESIDE_MODEL=test uv run fireside serve --dev --port 8000) &
backend_pid=$!

echo "==> 前端：pnpm dev :5173（/api 代理到 :8000）"
(cd "$root/frontend" && exec pnpm dev) &
frontend_pid=$!

# 任一进程退出（崩溃或被杀）就整体收摊；Ctrl-C 作用于整个进程组，同样走这里。
while kill -0 "$backend_pid" 2>/dev/null && kill -0 "$frontend_pid" 2>/dev/null; do
  sleep 1
done
if ! kill -0 "$backend_pid" 2>/dev/null; then
  echo "==> 后端进程退出，一并停止前端" >&2
else
  echo "==> 前端进程退出，一并停止后端" >&2
fi
