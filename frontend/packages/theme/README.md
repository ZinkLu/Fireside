# @fireside/theme

Independent, React-free theme contract, renderer and design tokens. Story-specific theme specifications and shared templates are persisted by the backend. This package owns the safe renderer and an offline fallback, rather than a separate frontend template catalog.

## API

- `ThemeSpec` is a versioned JSON document containing light/dark semantic palettes, an allowlisted procedural background, typography, density and radius choices. No arbitrary CSS, HTML, URLs or font imports are accepted.
- `normalizeThemeSpec(unknown)` validates each value, falls back for malformed or unsupported versions, and adjusts surfaces and foregrounds for readable contrast. It never mutates its input.
- `validateThemeSpec(unknown)` returns invalid field paths for authoring and write validation. Server validation remains authoritative.
- `themeVariables(spec, mode)` returns a plain CSS custom-property map. Use it on a preview element to render a draft without changing the active story.
- `applyTheme(element, spec, mode)` applies variables to a scope and returns cleanup. Its stack preserves the original inline values and priorities even when effects clean up out of order.

Import `@fireside/theme/tokens.css` once from the shared UI stylesheet. Apply the selected story's theme at the application root, and the default theme when leaving story routes. Each document includes both modes; the display preference selects which one is rendered and is separate from the persisted story specification.

## Token layers

`--fs-color-*` defines surfaces, foregrounds, semantic states, background treatments and charts. Text and state colors target at least 4.5:1 against their rendered surfaces. Background colors are blended into the selected mode and rendered using gradients or CSS patterns; there are no remote background assets.

`--fs-font-*`, `--fs-line-height-*`, `--fs-space-*`, `--fs-radius-*`, `--fs-shadow-*`, `--fs-control-height` and duration variables describe typography, spacing and component geometry. Font sizes are rem values using the browser's default 16px baseline, so the application must keep the root size at 100%. Density scales spacing and control height, not text size.

Legacy `--ty-*`, `--bg`, `--accent`, `--world-*` and `--creative-*` tokens are aliases emitted at every scope so local previews do not inherit a root-computed alias from another story. New components should consume canonical `--fs-*` tokens.

Run `pnpm --filter @fireside/theme test` for rendering, validation, contrast and scope lifecycle tests. After changing token defaults, run `pnpm --filter @fireside/theme tokens` to regenerate the committed fallback stylesheet.
