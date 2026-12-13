#!/usr/bin/env bash
set -euo pipefail
set -m

root="$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"

if [[ -n "${FIRESIDE_HOME:-}" ]]; then
  data_root="$FIRESIDE_HOME"
  # shellcheck disable=SC2088
  if [[ "$data_root" == "~" || "$data_root" == "~/"* ]]; then
    data_root="$HOME${data_root:1}"
  fi
  if [[ ! -e "$data_root" ]]; then
    echo "Create the selected workspace directory first: $FIRESIDE_HOME" >&2
    exit 1
  elif [[ ! -d "$data_root" ]]; then
    echo "Expected a directory: $FIRESIDE_HOME" >&2
    exit 1
  elif ! data_root="$(CDPATH='' cd -- "$data_root" && pwd)"; then
    echo "Cannot enter workspace: $FIRESIDE_HOME" >&2
    exit 1
  fi
  export FIRESIDE_HOME="$data_root"
  echo "Workspace: $FIRESIDE_HOME"
  if [[ ! -e "$data_root/fireside.db" && -z "${FIRESIDE_STORAGE__DB_PATH:-}" ]]; then
    echo "Starting a new database in this workspace" >&2
  fi
else
  unset FIRESIDE_HOME
  echo "Using the default workspace at ~/.fireside"
  echo "Set FIRESIDE_HOME to use another workspace"
fi
if [[ -z "${FIRESIDE_MODEL:-}" ]]; then
  unset FIRESIDE_MODEL
  echo "Using configured models (set FIRESIDE_MODEL=test for offline play)"
elif [[ "$FIRESIDE_MODEL" == "test" || "$FIRESIDE_MODEL" == test:* ]]; then
  echo "Using the deterministic offline model"
else
  echo "Model override: $FIRESIDE_MODEL"
fi

if [[ -z "${FIRESIDE_PRIVATE_SAMPLES:-}" && -d "$root/.data/private-samples" ]]; then
  export FIRESIDE_PRIVATE_SAMPLES="$root/.data/private-samples"
  echo "Private samples: $FIRESIDE_PRIVATE_SAMPLES"
fi

if [[ ! -x "$root/backend/.venv/bin/python" ]]; then
  echo "Installing backend dependencies with uv"
  (cd "$root/backend" && uv sync --locked)
fi
if [[ ! -d "$root/frontend/node_modules" ]]; then
  echo "Installing frontend dependencies with pnpm"
  (cd "$root/frontend" && pnpm install)
fi

backend_pid=""
frontend_pid=""

cleanup() {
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

echo "Backend on :8000 (restart after Python changes)"
(exec uv run --project "$root/backend" --locked fireside serve --dev --port 8000) &
backend_pid=$!

echo "Vite on :5173, proxying /api to :8000"
(cd "$root/frontend" && exec pnpm dev) &
frontend_pid=$!

while kill -0 "$backend_pid" 2>/dev/null && kill -0 "$frontend_pid" 2>/dev/null; do
  sleep 1
done
if ! kill -0 "$backend_pid" 2>/dev/null; then
  echo "Backend exited, stopping frontend" >&2
else
  echo "Frontend exited, stopping backend" >&2
fi
