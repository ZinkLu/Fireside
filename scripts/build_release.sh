#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
out=""
while (( $# > 0 )); do
  case "$1" in
    --out)  out="${2:-}"; shift 2 ;;
    --out=*) out="${1#*=}"; shift ;;
    *) echo "Unknown option $1 (usage: $0 --out DIRECTORY)" >&2; exit 2 ;;
  esac
done
if [[ -z "$out" ]]; then
  echo "Missing --out DIRECTORY" >&2
  exit 2
fi
mkdir -p "$out"
out="$(cd "$out" && pwd)"

for tool in pnpm uv rsync; do
  command -v "$tool" >/dev/null 2>&1 || { echo "Missing required command: ${tool}" >&2; exit 1; }
done

tmp="${TMPDIR:-/tmp}"
tmp="${tmp%/}"
stage="$(mktemp -d "$tmp/fireside-release-XXXXXX")"
trap 'rm -rf "$stage"' EXIT

echo "Typecheck and build frontend"
(cd "$root/frontend" && pnpm typecheck && pnpm --filter @fireside/web exec vite build --outDir "$stage/static")

echo "Stage backend sources"
rsync -a \
  --exclude .venv --exclude __pycache__ --exclude .pytest_cache --exclude .ruff_cache \
  --exclude build --exclude dist --exclude '.env*' --exclude .data \
  "$root/backend/" "$stage/backend/"

samples_src="$stage/backend/packages/fireside-samples/src/fireside_samples"
if [[ -e "$samples_src/play/night-at-the-opera" || -e "$samples_src/rules/cyberpunk-red" ||
      -e "$samples_src/rules/cyberpunk-red.rules.json" ]]; then
  echo "Move private material out of the source distribution" >&2
  exit 1
fi

echo "Embed frontend assets"
static_dir="$stage/backend/packages/fireside-server/src/fireside_server/static"
mkdir -p "$static_dir"
cp -R "$stage/static/." "$static_dir/"

echo "Build all workspace wheels"
(cd "$stage/backend" && uv build --all-packages --wheel --out-dir "$out" --no-create-gitignore)

echo "Release wheels"
ls -1 "$out"/*.whl
