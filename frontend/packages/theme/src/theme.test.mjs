import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { applyTheme, contrastRatio, DEFAULT_THEME, mixColors, normalizeThemeSpec, relativeLuminance, themeVariables, validateThemeSpec } from "./index.ts";

test("the color math matches known sRGB contrast values", () => {
  assert.equal(contrastRatio("#ffffff", "#000000"), 21);
  assert.equal(contrastRatio("#ffffff", "#ffffff"), 1);
  assert.equal(relativeLuminance("#000000"), 0);
  assert.equal(relativeLuminance("#ffffff"), 1);
});

test("invalid, incomplete and future documents fall back without interpolating CSS", () => {
  for (const input of [null, [], "color: red", { version: 2 }, { version: 99, light: { accent: "url(https://invalid.example)" } }]) {
    assert.deepEqual(normalizeThemeSpec(input), normalizeThemeSpec(DEFAULT_THEME));
  }
  const hostile = {
    ...DEFAULT_THEME,
    light: { ...DEFAULT_THEME.light, accent: "#fff; background: url(https://invalid.example)" },
    background: { kind: "url", color: "var(--secret)", secondary: "red", pattern: "url", angle: Infinity, opacity: NaN },
    typography: "url(https://invalid.example)",
  };
  assert.ok(validateThemeSpec(hostile).includes("light.accent"));
  assert.ok(validateThemeSpec(hostile).includes("background.opacity"));
  const normalized = normalizeThemeSpec(hostile);
  assert.deepEqual(validateThemeSpec(normalized), []);
  for (const value of Object.values(themeVariables(hostile))) assert.doesNotMatch(value, /url\(|invalid\.example|Infinity|NaN/);
});

test("all text, semantic state and button colors preserve AA contrast for adversarial palettes", () => {
  let seed = 52914;
  const color = () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return `#${(seed & 0xffffff).toString(16).padStart(6, "0")}`;
  };
  for (let iteration = 0; iteration < 80; iteration += 1) {
    const palette = Object.fromEntries(Object.keys(DEFAULT_THEME.light).map(key => [key, color()]));
    const spec = {
      ...DEFAULT_THEME,
      light: palette,
      dark: palette,
      background: { ...DEFAULT_THEME.background, kind: "gradient", color: color(), secondary: color(), opacity: 1 },
    };
    for (const mode of ["light", "dark"]) {
      const variables = themeVariables(spec, mode);
      const surfaces = ["bg", "surface", "panel", "raised"].map(key => variables[`--fs-color-${key}`]);
      surfaces.push(variables["--fs-background-color"]);
      const stops = variables["--fs-background-image"].match(/#[a-f0-9]{6}/g);
      for (let step = 0; step <= 16; step += 1) surfaces.push(mixColors(stops[0], stops[1], step / 16));
      for (const token of ["text", "muted", "faint", "accent", "danger", "success", "warning", "info"]) {
        const text = variables[`--fs-color-${token}`];
        for (const surface of surfaces) assert.ok(contrastRatio(text, surface) >= 4.5, `${mode} ${token} ${text} on ${surface}`);
      }
      for (const token of ["danger", "success", "warning", "info"]) {
        assert.ok(contrastRatio(variables[`--fs-color-${token}-text`], variables[`--fs-color-${token}-soft`]) >= 4.5);
      }
      for (const token of ["accent", "accent-hover"]) assert.ok(contrastRatio(variables["--fs-color-accent-text"], variables[`--fs-color-${token}`]) >= 4.5);
      assert.ok(contrastRatio(variables["--fs-color-accent"], variables["--fs-color-accent-soft"]) >= 4.5);
      assert.ok(contrastRatio(variables["--fs-color-private-text"], variables["--fs-color-private"]) >= 4.5);
      assert.ok(contrastRatio(variables["--fs-color-gm-text"], variables["--fs-color-gm"]) >= 4.5);
    }
  }
});

test("solid backgrounds, safe procedural backgrounds and dark mode retain independent settings", () => {
  const red = { ...DEFAULT_THEME, background: { ...DEFAULT_THEME.background, color: "#ff0000", opacity: 1 } };
  assert.notEqual(themeVariables(red)["--fs-background-color"], themeVariables(DEFAULT_THEME)["--fs-background-color"]);
  assert.equal(themeVariables(red)["--fs-background-image"], "none");
  const dark = themeVariables(red, "dark");
  assert.ok(relativeLuminance(dark["--fs-background-color"]) < 0.11);
  for (const pattern of ["grain", "grid"]) {
    const spec = { ...red, background: { ...red.background, kind: "pattern", pattern } };
    assert.match(themeVariables(spec)["--fs-background-image"], /gradient\(/);
    assert.doesNotMatch(themeVariables(spec)["--fs-background-image"], /url\(/);
  }
});

test("local previews include alias declarations, typography, radius and density", () => {
  const custom = { ...DEFAULT_THEME, typography: "sans", radius: "round", density: "compact" };
  const variables = themeVariables(custom);
  assert.equal(variables["--ty-accent"], "var(--fs-color-accent)");
  assert.equal(variables["--ink"], "var(--fs-color-text)");
  assert.equal(variables["--fs-font-narrative"], variables["--fs-font-ui"]);
  assert.equal(variables["--fs-radius-md"], "18px");
  assert.equal(variables["--fs-control-height"], "34px");
  assert.notEqual(variables["--fs-space-4"], themeVariables()["--fs-space-4"]);
});

function target() {
  const values = new Map([["--fs-color-accent", { value: "#123456", priority: "important" }], ["--unrelated", { value: "preserve", priority: "" }]]);
  return {
    style: {
      setProperty(key, value, priority = "") { values.set(key, { value, priority }); },
      getPropertyValue(key) { return values.get(key)?.value ?? ""; },
      getPropertyPriority(key) { return values.get(key)?.priority ?? ""; },
      removeProperty(key) { const value = values.get(key); values.delete(key); return value?.value ?? ""; },
    },
    values,
  };
}

test("theme cleanup restores original properties and priorities without story leakage", () => {
  const element = target();
  const original = new Map(element.values);
  const cleanFirst = applyTheme(element, DEFAULT_THEME, "light");
  const cleanSecond = applyTheme(element, DEFAULT_THEME, "dark");
  const current = element.style.getPropertyValue("--fs-color-bg");
  cleanFirst();
  assert.equal(element.style.getPropertyValue("--fs-color-bg"), current);
  cleanSecond();
  assert.deepEqual(element.values, original);
  cleanFirst();
  cleanSecond();
  assert.deepEqual(element.values, original);
});

test("nested scopes and previews restore the active parent theme", () => {
  const element = target();
  const cleanup = applyTheme(element, DEFAULT_THEME, "light");
  const before = new Map(element.values);
  const restore = applyTheme(element, DEFAULT_THEME, "dark");
  restore();
  assert.deepEqual(element.values, before);
  cleanup();
});

test("the CSS fallback is generated from the same runtime tokens for both modes", async () => {
  const css = await readFile(new URL("./tokens.css", import.meta.url), "utf8");
  for (const mode of ["light", "dark"]) {
    for (const [key, value] of Object.entries(themeVariables(DEFAULT_THEME, mode))) assert.ok(css.includes(`${key}: ${value};`), `${mode} ${key}`);
  }
});
