/** @type {import("stylelint").Config} */
export default {
  extends: ["stylelint-config-recommended"],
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
    "no-unknown-custom-properties": true,
    "declaration-property-value-no-unknown": true,
    "no-descending-specificity": null,
  },
};
