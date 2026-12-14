#!/usr/bin/env bash
# Test tiers. See README "开发约定与检查".
#   unit                 frontend node tests + backend unit tests under packages/ and libs/ and static gates (no server, no browser)
#   frontend-unit, backend-unit   one half of unit
#   smoke                the @smoke browser regressions (desktop only)
#   fast                 unit + smoke; what pre-commit runs
#   integration [BASE]   backend HTTP/WebSocket tests and browser specs selected by paths changed since BASE
#                        (default: merge-base with origin/main plus the working tree); pre-push runs this
#                        FIRESIDE_TEST_DRY_RUN=1 only prints the selection
#   full                 every unit, backend integration and browser test (CI / on demand)
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
pnpm_cmd=(pnpm)
command -v pnpm >/dev/null || pnpm_cmd=(npx -y pnpm@11.15.1)

# Backend tests that need no app container: architecture, copy, id and toolchain gates.
BACKEND_STATIC_GATES=(tests/test_architecture.py tests/test_user_copy_glossary.py tests/test_id_type_safety.py
  tests/test_toolchain.py)

frontend_unit() { (cd "$root/frontend" && "${pnpm_cmd[@]}" --silent test:unit); }
# Backend tests run in the project environment synced to uv.lock (.venv, or $UV_PROJECT_ENVIRONMENT).
backend_pytest() { (cd "$root/backend" && uv run --locked pytest "$@"); }
backend_unit() { backend_pytest -q packages libs "${BACKEND_STATIC_GATES[@]}"; }
smoke() { (cd "$root/frontend" && "${pnpm_cmd[@]}" --silent test:e2e:smoke); }

backend_integration() {
  # Arguments: test files under backend/tests, or "all".
  (( $# )) || return 0
  if [[ "$1" == all ]]; then
    local ignores=()
    for gate in "${BACKEND_STATIC_GATES[@]}"; do ignores+=(--ignore="$gate"); done
    backend_pytest -q tests "${ignores[@]}"
  else
    backend_pytest -q "$@"
  fi
}

browser() {
  # Arguments: spec files under frontend/e2e, or "all".
  (( $# )) || return 0
  cd "$root/frontend"
  if [[ "$1" == all ]]; then "${pnpm_cmd[@]}" --silent test:e2e; else "${pnpm_cmd[@]}" --silent exec playwright test "$@"; fi
}

# Path rules for conditional integration runs. Each line: <path regex>;<backend tests or all>;<browser specs or all>
RULES='
^backend/(pyproject\.toml|uv\.lock)$;all;all
^backend/(packages/(fireside|fireside-(server|bootstrap)|fireside-samples/src/fireside_samples/service)|libs/fireside-(kernel|ioc))/;all;
^backend/(packages|libs)/[^/]+/pyproject\.toml$;all;all
^backend/packages/fireside-models/;all;
^backend/tests/(conftest\.py|support/);all;
^backend/packages/fireside-(play|access)/;tests/test_game_routes.py tests/test_game_recap_routes.py tests/test_realtime.py tests/test_access_routes.py tests/test_server_guards.py tests/test_eval_pipeline.py;e2e/play.spec.ts e2e/experience.spec.ts e2e/responsive-workspaces.spec.ts
^backend/(packages/fireside-(authoring|agents|llm)|libs/fireside-llmkit)/;tests/test_authoring.py tests/test_authoring_defaults.py tests/test_authoring_merge.py tests/test_authoring_replies.py tests/test_authoring_search.py tests/test_model_catalog_api.py tests/test_yaml_config.py;e2e/assistant.spec.ts
^backend/(libs/fireside-docs|packages/fireside-editor)/;tests/test_authoring.py tests/test_authoring_merge.py tests/test_worlds_routes.py tests/test_document_collab.py;e2e/entry-editing.spec.ts e2e/assistant.spec.ts
^backend/libs/fireside-files/;tests/test_workspace_backup.py tests/test_doctor.py tests/test_server_guards.py tests/test_storage_s3.py tests/test_storage_s3_live.py;
^backend/libs/fireside-websearch/;tests/test_authoring_search.py;
^backend/libs/fireside-dice/;tests/test_game_routes.py;e2e/play.spec.ts e2e/experience.spec.ts e2e/experience-layout.spec.ts e2e/responsive-workspaces.spec.ts
^backend/libs/fireside-calc/;tests/test_rules_restart.py;e2e/play.spec.ts e2e/authoring.spec.ts e2e/desktop-boundary.spec.ts
^backend/packages/fireside-(store|editor|authoring|samples|media)/;tests/test_workspace_backup.py tests/test_world_overlays.py tests/test_original_sample.py tests/test_sample_folders.py tests/test_worlds_routes.py tests/test_modules_routes.py tests/test_rules_restart.py tests/test_doctor.py tests/test_document_index_lifecycle.py tests/test_document_collab.py tests/test_storage_s3.py;e2e/authoring.spec.ts e2e/entry-editing.spec.ts e2e/workspace-state.spec.ts e2e/workspace-layout.spec.ts e2e/table-artwork.spec.ts
^backend/packages/fireside-samples/;;e2e/module-cover.spec.ts e2e/stage-framing.spec.ts
^scripts/dev\.sh$;tests/test_dev_script.py;
^backend/scripts/eval/;tests/test_eval_pipeline.py;
^frontend/(package\.json|pnpm-lock\.yaml|playwright\.config\.ts)$;;all
^frontend/e2e/(helpers\.ts|server\.mjs|backend\.py)$;;all
^frontend/packages/(ui|play-ui|dice-stage|theme|domain|api-client)/;;all
^frontend/packages/web/src/(app|shared|entities|widgets)/;;all
^frontend/packages/web/(index\.html|vite\.config\.ts|package\.json)$;;all
^frontend/packages/web/src/(widgets/table|pages/(table|lobby|join|home)/);;e2e/immersive-story.spec.ts e2e/story-wiring.spec.ts e2e/story-scroll.spec.ts e2e/stage-framing.spec.ts e2e/play.spec.ts e2e/experience.spec.ts e2e/experience-layout.spec.ts e2e/responsive-workspaces.spec.ts e2e/table-artwork.spec.ts e2e/navigation.spec.ts e2e/lobby-recent-games.spec.ts e2e/desktop-boundary.spec.ts
^frontend/packages/(editor/|web/src/features/authoring);;e2e/entry-editing.spec.ts e2e/assistant.spec.ts e2e/authoring.spec.ts
^frontend/packages/web/src/(features/(modules|samples)|pages/(module|world|rule)s?/);;e2e/authoring.spec.ts e2e/entry-editing.spec.ts e2e/workspace-layout.spec.ts e2e/workspace-state.spec.ts e2e/navigation.spec.ts e2e/desktop-boundary.spec.ts
'

integration() {
  local base="${1:-}"
  if [[ -z "$base" ]]; then base="$(git -C "$root" merge-base HEAD origin/main 2>/dev/null || echo HEAD)"; fi
  local changed
  changed="$( { git -C "$root" diff --name-only "$base"; git -C "$root" ls-files --others --exclude-standard; } | sort -u)"
  local -A back=() front=()
  local back_all=0 front_all=0 path pattern tests specs item
  while IFS= read -r path; do
    [[ -z "$path" || "$path" == *.test.mjs ]] && continue
    [[ "$path" =~ ^backend/tests/test_[^/]*\.py$ ]] && back[${path#backend/}]=1
    [[ "$path" =~ ^frontend/e2e/[^/]*\.spec\.ts$ ]] && front[${path#frontend/}]=1
    while IFS=';' read -r pattern tests specs; do
      [[ -z "$pattern" || ! "$path" =~ $pattern ]] && continue
      for item in $tests; do if [[ "$item" == all ]]; then back_all=1; else back[$item]=1; fi; done
      for item in $specs; do if [[ "$item" == all ]]; then front_all=1; else front[$item]=1; fi; done
    done <<< "$RULES"
  done <<< "$changed"
  local -a back_args=() front_args=()
  if (( back_all )); then back_args=(all); else for item in "${!back[@]}"; do back_args+=("${item#backend/}"); done; fi
  if (( front_all )); then front_args=(all); else for item in "${!front[@]}"; do front_args+=("$item"); done; fi
  echo "integration since ${base:0:12}: backend=[${back_args[*]:-none}] browser=[${front_args[*]:-none}]"
  [[ -n "${FIRESIDE_TEST_DRY_RUN:-}" ]] && return 0
  backend_integration "${back_args[@]}"
  browser "${front_args[@]}"
}

case "${1:-fast}" in
  unit) frontend_unit; backend_unit ;;
  frontend-unit) frontend_unit ;;
  backend-unit) backend_unit ;;
  smoke) smoke ;;
  fast) frontend_unit; backend_unit; smoke ;;
  integration) integration "${2:-}" ;;
  full) frontend_unit; backend_pytest -q; browser all ;;
  *) echo "usage: scripts/test.sh [unit|smoke|fast|integration [BASE]|full]" >&2; exit 2 ;;
esac
