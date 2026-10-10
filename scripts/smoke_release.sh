#!/usr/bin/env bash
# 发行冒烟：在隔离环境安装本地 wheel，验证单命令启动、健康检查、OpenRouter 提供方、
# 示例安装与子路由刷新。用法：scripts/smoke_release.sh --wheels <build_release.sh 的产物目录>
# 失败时保留现场目录（含 server.log）便于排查；设 FIRESIDE_SMOKE_KEEP=1 则成功也保留。
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
wheels=""
while (( $# > 0 )); do
  case "$1" in
    --wheels)  wheels="${2:-}"; shift 2 ;;
    --wheels=*) wheels="${1#*=}"; shift ;;
    *) echo "未知参数：$1（用法：$0 --wheels <目录>）" >&2; exit 2 ;;
  esac
done
if [[ -z "$wheels" || ! -d "$wheels" ]]; then
  echo "缺少 --wheels <目录>（scripts/build_release.sh --out 的产物目录）" >&2
  exit 2
fi
wheels="$(cd "$wheels" && pwd)"

for tool in uv curl; do
  command -v "$tool" >/dev/null 2>&1 || { echo "缺 ${tool}，请先安装" >&2; exit 1; }
done

version="$(sed -n 's/^version = "\(.*\)"$/\1/p' "$root/backend/pyproject.toml" | head -1)"
if [[ -z "$version" ]]; then
  echo "无法从 backend/pyproject.toml 读取版本号" >&2
  exit 1
fi

# macOS 的 TMPDIR 带尾斜杠：先去掉，避免拼出 // 双斜杠路径（与 Python 规范化路径比对时前缀对不上）。
tmp="${TMPDIR:-/tmp}"
tmp="${tmp%/}"
work="$(mktemp -d "$tmp/fireside-installed-XXXXXX")"
server_pid=""
cleanup() {
  local code=$?
  if [[ -n "$server_pid" ]]; then
    kill "$server_pid" 2>/dev/null || true
    wait "$server_pid" 2>/dev/null || true
  fi
  if (( code == 0 )) && [[ -z "${FIRESIDE_SMOKE_KEEP:-}" ]]; then
    rm -rf "$work"
  else
    echo "保留现场目录：${work}（日志：${work}/server.log）" >&2
  fi
}
trap cleanup EXIT

echo "==> 隔离环境安装 fireside==$version"
uv venv "$work/venv"
py="$work/venv/bin/python"
uv pip install --python "$py" --find-links "$wheels" "fireside==$version"

echo "==> 校验导入来自安装环境（而非源码 checkout）"
probe="$("$py" -c 'import fireside_server; print(fireside_server.__file__)')"
if [[ "$probe" != "$work/venv/"* ]]; then
  echo "导入越界：$probe" >&2
  exit 1
fi

port="$("$py" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')"
base="http://127.0.0.1:$port"
export FIRESIDE_MODEL=test PYTHONDONTWRITEBYTECODE=1
unset PYTHONPATH

echo "==> 启动安装版服务（端口 ${port}）"
(cd "$work" && "$work/venv/bin/fireside" --home "$work/home" serve --port "$port" >"$work/server.log" 2>&1) &
server_pid=$!

deadline=$((SECONDS + 30))
until curl -fsS --max-time 1 "$base/api/v1/health" >/dev/null 2>&1; do
  if ! kill -0 "$server_pid" 2>/dev/null || (( SECONDS >= deadline )); then
    echo "安装版服务未能在 30 秒内启动，日志如下：" >&2
    cat "$work/server.log" >&2
    exit 1
  fi
  sleep 0.2
done

echo "==> 验证首页与静态资源"
content_type="$(curl -fsS -o /dev/null -w '%{content_type}' "$base/")"
if [[ "$content_type" != text/html* ]]; then
  echo "首页 Content-Type 异常：$content_type" >&2
  exit 1
fi
html="$(curl -fsS "$base/")"
if ! grep -q '<div id="root">' <<<"$html"; then
  echo "首页缺少前端挂载点" >&2
  exit 1
fi
asset="$(grep -o 'src="/assets/[^"]*\.js"' <<<"$html" | head -1 | cut -d'"' -f2)"
if [[ -z "$asset" ]]; then
  echo "首页缺少构建产物 JS" >&2
  exit 1
fi
asset_size="$(curl -fsS "$base$asset" | wc -c | tr -d ' ')"
if (( asset_size <= 100 )); then
  echo "构建产物 JS 过小（${asset_size} 字节）" >&2
  exit 1
fi

echo "==> 验证 OpenRouter 提供方与图像模型"
curl -fsS "$base/api/v1/settings/providers" | "$py" -c '
import json, sys
providers = json.load(sys.stdin)["providers"]
assert any(p["name"] == "openrouter" and "media" in p["kinds"] for p in providers), "缺 OpenRouter 媒体提供方"
'
curl -fsS "$base/api/v1/media/models" | "$py" -c '
import json, sys
models = json.load(sys.stdin)
assert any(
    m["id"] == "openrouter:recraft/recraft-v4.1-flash" and m["provider"] == "openrouter" for m in models
), "安装版缺 OpenRouter 图像模型"
'

echo "==> 安装示例世界并验证子路由刷新"
status="$(curl -sS -o "$work/sample.json" -w '%{http_code}' -X POST "$base/api/v1/samples/gray-harbor/install?fresh=true")"
if [[ "$status" != "201" ]]; then
  echo "示例安装失败：HTTP $status" >&2
  cat "$work/sample.json" >&2 || true
  exit 1
fi
channel="$("$py" -c 'import json, sys; print(json.load(open(sys.argv[1]))["channel_id"])' "$work/sample.json")"
for route in "/channels/$channel" "/channels/$channel/lines" "/settings"; do
  body="$(curl -fsS "$base$route")"
  if [[ "$body" != "$html" ]]; then
    echo "子路由刷新不一致：$route" >&2
    exit 1
  fi
done

echo "安装版冒烟通过：CLI 启动、健康检查、OpenRouter 提供方与模型、示例安装、静态资源与子路由刷新"
