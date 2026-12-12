// The table's small-phone and wide layouts flank TABLE_BREAKPOINTS in tableWings.ts.
const widths = ["480px", "720px", "900px", "1100px", "1360px"];

// Only mixes of tokens (optionally with transparency) are token-based colors.
const tokenMix = String.raw`/^color-mix\(in (?:srgb|oklab),\s*var\(--[\w-]+\) [\d.]+%,\s*(?:var\(--[\w-]+\)|transparent)\)$/`;

/** @type {import("stylelint").Config} */
export default {
  extends: ["stylelint-config-recommended"],
  plugins: ["stylelint-declaration-strict-value"],
  processors: ["./scripts/stylelint-media.mjs"],
  overrides: [
    {
      files: ["packages/theme/src/tokens.css"],
      rules: { "color-no-hex": null, "color-named": null },
    },
  ],
  referenceFiles: [
    "packages/theme/src/tokens.css",
    "packages/ui/src/styles/base.css",
    "packages/play-ui/src/styles/layout.css",
    "packages/play-ui/src/styles/procedural.css",
  ],
  rules: {
    "selector-pseudo-class-no-unknown": [
      true,
      { ignorePseudoClasses: ["global", "local"] },
    ],
    "layer-name-pattern": [
      "^(tokens|base|ui-primitives|components|features)$",
      { message: "Use one of the declared cascade layers: tokens, base, ui-primitives, components, features." },
    ],
    "selector-max-id": 0,
    "selector-max-specificity": "0,3,0",
    "color-no-hex": true,
    "color-named": "never",
    "scale-unlimited/declaration-strict-value": [
      ["color", "background-color", "border-color", "z-index", "border-radius", "box-shadow", "font-size"],
      {
        ignoreFunctions: false,
        ignoreValues: { color: tokenMix, "background-color": tokenMix, "border-color": tokenMix },
      },
    ],
    "declaration-property-value-allowed-list": {
      "font-weight": ["400", "500", "700", "inherit"],
    },
    "media-feature-name-value-allowed-list": {
      width: widths, "min-width": widths, "max-width": widths,
    },
    "declaration-no-important": true,
    "no-unknown-custom-properties": true,
    "declaration-property-value-no-unknown": true,
    "no-descending-specificity": null,
  },
};
