#!/usr/bin/env bash
# 打发行包：前端 typecheck + Vite 构建 → 嵌入 fireside-server/static → uv build 全 workspace wheel。
# 用法：scripts/build_release.sh --out <目录>（产物为 *.whl，供 smoke_release.sh 验证）
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
out=""
while (( $# > 0 )); do
  case "$1" in
    --out)  out="${2:-}"; shift 2 ;;
    --out=*) out="${1#*=}"; shift ;;
    *) echo "未知参数：$1（用法：$0 --out <目录>）" >&2; exit 2 ;;
  esac
done
if [[ -z "$out" ]]; then
  echo "缺少 --out <目录>" >&2
  exit 2
fi
mkdir -p "$out"
out="$(cd "$out" && pwd)"

for tool in pnpm uv rsync; do
  command -v "$tool" >/dev/null 2>&1 || { echo "缺 ${tool}，请先安装" >&2; exit 1; }
done

tmp="${TMPDIR:-/tmp}"
tmp="${tmp%/}"
stage="$(mktemp -d "$tmp/fireside-release-XXXXXX")"
trap 'rm -rf "$stage"' EXIT

echo "==> 前端 typecheck + Vite 构建"
(cd "$root/frontend" && pnpm typecheck && pnpm --filter web exec vite build --outDir "$stage/static")

echo "==> 复制后端到临时 staging（排除本地运行数据与虚拟环境）"
# 排除项与原 Python 版一致：.venv / __pycache__ / 缓存 / build / dist / 旧 MVP packages / .env* / .data
rsync -a \
  --exclude .venv --exclude __pycache__ --exclude .pytest_cache --exclude .ruff_cache \
  --exclude build --exclude dist --exclude packages --exclude '.env*' --exclude .data \
  "$root/backend/" "$stage/backend/"

echo "==> 嵌入前端静态资源"
static_dir="$stage/backend/libs/fireside-server/src/fireside_server/static"
mkdir -p "$static_dir"
cp -R "$stage/static/." "$static_dir/"

echo "==> uv build（全部 workspace wheel）"
(cd "$stage/backend" && uv build --all-packages --wheel --out-dir "$out" --no-create-gitignore)

echo "==> 产物："
ls -1 "$out"/*.whl
