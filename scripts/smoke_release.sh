#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
wheels=""
while (( $# > 0 )); do
  case "$1" in
    --wheels)  wheels="${2:-}"; shift 2 ;;
    --wheels=*) wheels="${1#*=}"; shift ;;
    *) echo "Unknown option $1 (usage: $0 --wheels DIRECTORY)" >&2; exit 2 ;;
  esac
done
if [[ -z "$wheels" || ! -d "$wheels" ]]; then
  echo "Pass the release directory with --wheels DIRECTORY" >&2
  exit 2
fi
wheels="$(cd "$wheels" && pwd)"

for tool in uv curl; do
  command -v "$tool" >/dev/null 2>&1 || { echo "Missing required command: ${tool}" >&2; exit 1; }
done

version="$(sed -n 's/^version = "\(.*\)"$/\1/p' "$root/backend/packages/fireside/pyproject.toml" | head -1)"
if [[ -z "$version" ]]; then
  echo "Failed to read project version" >&2
  exit 1
fi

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
    echo "Retained work directory ${work} and log ${work}/server.log" >&2
  fi
}
trap cleanup EXIT

echo "Install fireside==$version in an isolated environment"
uv venv --python 3.13 "$work/venv"
py="$work/venv/bin/python"
# Constrain the resolver to the built wheels. Only the product is requested, so a missing
# dependency edge still leaves the corresponding member absent from the installation.
"$py" -I - "$wheels" "$root/backend" > "$work/workspace-wheels.txt" <<'PYTHON'
import sys
import tomllib
from pathlib import Path
from zipfile import ZipFile

wheels, backend = map(Path, sys.argv[1:])
for manifest in sorted([*backend.glob("libs/*/pyproject.toml"), *backend.glob("packages/*/pyproject.toml")]):
    config = tomllib.loads(manifest.read_text())
    project = config["project"]
    name, version = project["name"], project["version"]
    dist = name.replace("-", "_")
    package = config.get("tool", {}).get("uv", {}).get("build-backend", {}).get("module-name", dist)
    (wheel,) = wheels.glob(f"{dist}-{version}-*.whl")
    with ZipFile(wheel) as archive:
        names = archive.namelist()
    top = {entry.split("/")[0] for entry in names}
    if top != {package, f"{dist}-{version}.dist-info"} or f"{package}/__init__.py" not in names:
        raise SystemExit(f"{wheel.name} must ship the single package {package}, found {sorted(top)}")
    if any("tests" in entry.split("/") for entry in names):
        raise SystemExit(f"{wheel.name} ships unit tests")
    print(f"{name} @ {wheel.as_uri()}")
PYTHON
uv pip install --python "$py" -c "$work/workspace-wheels.txt" "fireside==$version"

echo "Verify installed imports and packaged resources"
"$py" -I - "$work/workspace-wheels.txt" <<'PYTHON'
import pkgutil
import sys
from importlib import import_module, metadata, resources
from pathlib import Path

import fireside_models

for requirement in Path(sys.argv[1]).read_text().splitlines():
    name = requirement.split()[0]
    package = "fireside_cli" if name == "fireside" else name.replace("-", "_")
    if not Path(import_module(package).__file__).is_relative_to(sys.prefix):
        raise SystemExit(f"{name} must be installed inside the smoke environment")
    metadata.distribution(name)  # Check the distribution metadata as well as the import.

for module in pkgutil.iter_modules(fireside_models.__path__, "fireside_models."):
    import_module(module.name)
for package, *parts in (
    ("fireside_play.prompts", "gm_shared.md"),
    ("fireside_play.prompts", "gm_front.md"),
    ("fireside_llm.models", "models_dev.json"),
    ("fireside_llm._providers", "test_scripts.json"),
    ("fireside_store.schema", "baseline", "schema.sql"),
    ("fireside_store.schema", "script.py.mako"),
    ("fireside_store.schema", "versions", "0001_v2_baseline.py"),
    ("fireside_samples", "rules", "dnd5e-srd", "Credits.md"),
    ("fireside_samples", "worlds", "dnd5e-srd", "world.md"),
    ("fireside_samples", "play", "spring-pavilion", "module.md"),
    ("fireside_samples", "play", "spring-pavilion", "assets", "L01-spring-pavilion-default.png"),
    ("fireside_server", "static", "index.html"),
):
    if not resources.files(package).joinpath(*parts).is_file():
        raise SystemExit(f"Missing packaged resource: {package} {'/'.join(parts)}")
PYTHON

port="$("$py" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')"
base="http://127.0.0.1:$port"
export FIRESIDE_MODEL=test PYTHONDONTWRITEBYTECODE=1
unset PYTHONPATH

echo "Start the installed server on port ${port}"
(cd "$work" && exec "$work/venv/bin/fireside" --home "$work/home" serve --port "$port" >"$work/server.log" 2>&1) &
server_pid=$!

deadline=$((SECONDS + 30))
until curl -fsS --max-time 1 "$base/api/v1/health" >/dev/null 2>&1; do
  if ! kill -0 "$server_pid" 2>/dev/null || (( SECONDS >= deadline )); then
    echo "Installed server missed its startup deadline" >&2
    cat "$work/server.log" >&2
    exit 1
  fi
  sleep 0.2
done

echo "Verify homepage and static assets"
content_type="$(curl -fsS -o /dev/null -w '%{content_type}' "$base/")"
if [[ "$content_type" != text/html* ]]; then
  echo "Unexpected homepage content type: $content_type" >&2
  exit 1
fi
html="$(curl -fsS "$base/")"
if ! grep -q '<div id="root">' <<<"$html"; then
  echo "Homepage is missing the app mount point" >&2
  exit 1
fi
asset="$(grep -o 'src="/assets/[^"]*\.js"' <<<"$html" | head -1 | cut -d'"' -f2)"
if [[ -z "$asset" ]]; then
  echo "Homepage is missing its JavaScript entry" >&2
  exit 1
fi
asset_size="$(curl -fsS "$base$asset" | wc -c | tr -d ' ')"
if (( asset_size <= 100 )); then
  echo "JavaScript asset is only ${asset_size} bytes" >&2
  exit 1
fi

echo "Verify the offline model catalog"
curl -fsS "$base/api/v1/models" | "$py" -c '
import json, sys
models = [model["id"] for model in json.load(sys.stdin)]
assert models == ["test:default"], f"Unexpected offline models: {models}"
'

echo "Install the sample, start a game and refresh its route"
sample="$(curl -fsS "$base/api/v1/play/library" | "$py" -c 'import json, sys; print(json.load(sys.stdin)["samples"][0]["name"])')"
status="$(curl -sS -o "$work/sample.json" -w '%{http_code}' -X POST "$base/api/v1/play/samples/$sample")"
if [[ "$status" != "201" ]]; then
  echo "Sample installation failed (HTTP $status)" >&2
  cat "$work/sample.json" >&2 || true
  exit 1
fi
version_id="$("$py" -c 'import json, sys; print(json.load(open(sys.argv[1]))["module_version_id"])' "$work/sample.json")"
status="$(curl -sS -o "$work/game.json" -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
  -d '{"title":"Smoke test","seats":[]}' "$base/api/v1/module-versions/$version_id/games")"
if [[ "$status" != "201" ]]; then
  echo "Game creation failed (HTTP $status)" >&2
  cat "$work/game.json" >&2 || true
  exit 1
fi
game_id="$("$py" -c 'import json, sys; print(json.load(open(sys.argv[1]))["id"])' "$work/game.json")"
for route in "/play" "/play/$game_id" "/modules"; do
  body="$(curl -fsS "$base$route")"
  if [[ "$body" != "$html" ]]; then
    echo "Unexpected response on refresh: $route" >&2
    exit 1
  fi
done

echo "Upload an image, read its preview and check media integrity"
"$py" -I -c 'import sys; from PIL import Image; Image.new("RGB", (600, 300), (180, 60, 40)).save(sys.argv[1], "PNG")' \
  "$work/upload.png"
status="$(curl -sS -o "$work/media.json" -w '%{http_code}' -F "file=@$work/upload.png;type=image/png" "$base/api/v1/media")"
if [[ "$status" != "201" ]]; then
  echo "Media upload failed (HTTP $status)" >&2
  cat "$work/media.json" >&2 || true
  exit 1
fi
read -r media_id media_key < <("$py" -c '
import json, sys
media = json.load(open(sys.argv[1]))
assert (media["mime"], media["width"], media["height"]) == ("image/png", 600, 300), media
assert media["image"] == {"key": media["key"], "width": 600, "height": 300, "face": "face-150-0-300"}, media
print(media["id"], media["key"])
' "$work/media.json")
curl -fsS -o "$work/original" "$base/api/v1/media/$media_id/content"
cmp -s "$work/original" "$work/upload.png" || { echo "The stored original differs from the upload" >&2; exit 1; }
curl -fsS -D "$work/thumb.headers" -o "$work/thumb" "$base/api/v1/media/img/$media_key/thumb.webp"
grep -qi '^cache-control: public, max-age=31536000, immutable' "$work/thumb.headers" \
  || { echo "The image rendition is not cached as immutable" >&2; cat "$work/thumb.headers" >&2; exit 1; }
"$py" -I -c 'import sys; from PIL import Image; im = Image.open(sys.argv[1]); assert (im.format, im.size) == ("WEBP", (256, 128))' \
  "$work/thumb"
(cd "$work" && "$work/venv/bin/fireside" --home "$work/home" --json media check) | "$py" -c '
import json, sys
checks = {check["name"]: check["status"] for check in json.load(sys.stdin)}
assert checks == {"blobs_missing": "ok", "blobs_orphans": "ok", "blobs_integrity": "ok"}, checks
'

echo "Installed release passed all smoke checks"
