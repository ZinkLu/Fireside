# anti-slop provenance

- **Source repository**: https://github.com/dmmulroy/anti-slop
- **Source commit**: `63dbb09f73438e550a6991dc6d778f979ffbf183` (shallow clone taken 2026-11-25; assets copied verbatim from `skills/install-anti-slop/assets/anti-slop/`)
- **Installed entry point**: `frontend/scripts/oxlint/anti-slop/index.ts` (generic plugin, registered as `anti-slop` in `frontend/oxlint.config.ts`)
- **Dependencies**: `oxlint@1.95.0` and `@oxlint/plugins@1.95.0`, pinned exactly as devDependencies of `frontend/package.json` so both move together on upgrade.

## Intentional deviations from the default fresh install

1. **Destination path**: `frontend/scripts/oxlint/anti-slop/` instead of the default `tools/oxlint/anti-slop/`, matching this repository's established `scripts/` tooling layout (`scripts/fsd.mjs`, `scripts/generate-api.mjs`). The `ignorePatterns` entry in `frontend/oxlint.config.ts` follows this path.
2. **Effect plugin not installed**: no package manifest in this repository declares `effect`; per the install skill, the opt-in Effect entry point is skipped.
3. **`categories: {}` in `frontend/oxlint.config.ts`**: Oxlint's built-in rule categories are disabled so this linter runs exactly the anti-slop rule set plus `oxc/no-accumulating-spread`. The repository's general linting stays with ESLint (`eslint.config.js`, typescript-eslint strictTypeChecked); oxlint is not intended to duplicate it.
4. **`no-runtime-typeof` enabled as `["error", { allowInTypeGuards: true }]`**: the documented option for schema-free projects (upstream README). This repository has no runtime schema library; type-predicate guards are the sanctioned boundary decoders (see `packages/domain/src/json.ts`).
5. **Extra ignore**: `packages/api-client/src/generated.ts` (generated from the backend OpenAPI contract via `pnpm gen:api`) is ignored alongside the standard agent-tooling patterns.

The nested `vendor/eslint-stylistic/LICENSE` and `vendor/eslint-stylistic/UPSTREAM.md` travel unmodified with the vendored `require-readable-spacing` rule.
