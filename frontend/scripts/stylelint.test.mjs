import assert from "node:assert/strict";
import { test } from "node:test";
import stylelint from "stylelint";

async function violations(code, codeFilename = "packages/ui/src/styles/controls.css") {
  const { results: [result] } = await stylelint.lint({ code, codeFilename });

  assert.deepEqual(result.invalidOptionWarnings, []);

  return result.warnings.map(warning => warning.rule);
}

test("the theme source alone can define literal colors", async () => {
  const css = ":root { --a: #fff; --b: white; }";

  assert.deepEqual(await violations(css, "packages/theme/src/tokens.css"), []);
  assert.deepEqual((await violations(css, "packages/theme/src/other.css")).sort(), ["color-named", "color-no-hex"]);
});

test("design values require tokens, including values written as functions", async () => {
  const errors = await violations(`
    .example {
      color: rgb(8 9 10);
      background-color: hsl(120deg 80% 50%);
      border-color: transparent;
      z-index: 7;
      border-radius: 6px;
      box-shadow: 0 0 1px var(--line);
      font-size: clamp(12px, 1vw, 15px);
      font-weight: 600;
    }
  `);

  assert.equal(errors.filter(rule => rule === "scale-unlimited/declaration-strict-value").length, 7);
  assert.ok(errors.includes("declaration-property-value-allowed-list"));
  assert.deepEqual(await violations(".example { color: color-mix(in srgb, var(--text) 80%, rgb(1 2 3)); }"), [
    "scale-unlimited/declaration-strict-value",
  ]);
  assert.deepEqual(await violations(`
    .example:focus { color: color-mix(in srgb, var(--text) 80%, transparent); box-shadow: var(--focus-ring); }
    .example strong { font: var(--type-label); font-weight: inherit; }
  `), []);
});

test("media widths include range syntax and selectors stop at three classes", async () => {
  const errors = await violations(`
    @media (min-width: 721px) and (max-width: 1279px) { .a.b.c.d { padding: 0; } }
    @media (width > 901px) { .a { padding: 0; } }
  `);

  assert.equal(errors.filter(rule => rule === "media-feature-name-value-allowed-list").length, 3);
  assert.ok(errors.includes("selector-max-specificity"));
  assert.deepEqual(await violations("@media (720px < width < 1360px) { .a.b.c { padding: 0; } }"), []);
});

test("only print and reduced motion allow important, even across adjacent blocks", async () => {
  const rule = ".a { display: none !important; }";

  assert.deepEqual(await violations(`@media print { ${rule} } @media (prefers-reduced-motion: reduce) { ${rule} }`), []);

  const errors = await violations(`
    @layer base {
      @media print { ${rule} } ${rule}
      @media (prefers-reduced-motion: reduce) { ${rule} .a { font-weight: 600; } }
      @media (prefers-reduced-motion: no-preference) { ${rule} }
      @media print, screen { ${rule} }
    }
  `);

  assert.equal(errors.filter(name => name === "declaration-no-important").length, 3);
  assert.ok(errors.includes("declaration-property-value-allowed-list"));
});
