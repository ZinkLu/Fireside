import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { renderTokens } from "../scripts/generate-tokens.mjs";
import {
  FIRESIDE_THEME,
  MODULE_THEME_PRESETS,
  contrastRatio,
  deriveAccentPalette,
  findModuleTheme,
  moduleThemeVariables,
  relativeLuminance,
} from "./index.ts";

const tokens = JSON.parse(await readFile(new URL("../tokens.json", import.meta.url), "utf8"));

test("tokens.css is generated from tokens.json", async () => {
  assert.equal(await readFile(new URL("./tokens.css", import.meta.url), "utf8"), await renderTokens());
});

test("every text level stays readable on every dark surface", () => {
  const color = Object.fromEntries(tokens.color.tokens.map((token) => [token.name, token.value]));

  for (const { id } of tokens.color.themes) {
    for (const text of ["text", "text-2", "text-3", "accent-ink", "brass", "success", "danger", "warning", "crit-success", "crit-fail", "private"]) {
      for (const surface of ["bg-base", "bg-panel", "bg-raised", "bg-overlay", "bg-field"]) {
        const ratio = contrastRatio(color[text][id], color[surface][id]);
        assert.ok(ratio >= 4.5, `${id}: ${text} on ${surface} is ${ratio.toFixed(2)}`);
      }
    }

    assert.ok(contrastRatio(color["on-accent"][id], color.accent[id]) >= 4.5, `${id}: on-accent`);
    assert.ok(contrastRatio(color["on-inverse"][id], color["bg-inverse"][id]) >= 4.5, `${id}: on-inverse`);
    assert.ok(contrastRatio(color["paper-ink"][id], color.paper[id]) >= 7, `${id}: paper-ink on paper`);
    assert.ok(contrastRatio(color["paper-muted"][id], color.paper[id]) >= 4.5, `${id}: paper-muted on paper`);
    assert.ok(contrastRatio(color["paper-dim"][id], color.paper[id]) >= 4.5, `${id}: paper-dim on paper`);
    assert.ok(contrastRatio(color["review-vermilion"][id], color.paper[id]) >= 4.5, `${id}: review-vermilion on paper`);
    assert.ok(contrastRatio(color["review-conflict-green"][id], color.paper[id]) >= 4.5, `${id}: review-conflict-green on paper`);
  }
});

test("every module theme preset meets WCAG AA contrast across its tinted surfaces", () => {
  const color = Object.fromEntries(tokens.color.tokens.map((token) => [token.name, token.value.night]));

  for (const preset of MODULE_THEME_PRESETS) {
    const vars = moduleThemeVariables(preset);

    const surfaces = [
      vars["--bg-base"] ?? color["bg-base"],
      vars["--bg-panel"] ?? color["bg-panel"],
      vars["--bg-raised"] ?? color["bg-raised"],
      vars["--bg-overlay"] ?? color["bg-overlay"],
      vars["--bg-field"] ?? color["bg-field"],
    ];

    const inks = {
      text: vars["--text"] ?? color.text,
      "text-2": vars["--text-2"] ?? color["text-2"],
      "text-3": vars["--text-3"] ?? color["text-3"],
      "accent-ink": preset.colors.accentInk,
      brass: preset.colors.brass,
      success: color.success,
      danger: color.danger,
      warning: color.warning,
      "crit-success": color["crit-success"],
      "crit-fail": color["crit-fail"],
      private: color.private,
    };

    for (const surface of surfaces) {
      for (const [name, ink] of Object.entries(inks)) {
        const ratio = contrastRatio(ink, surface);
        assert.ok(ratio >= 4.5, `${preset.id}: ${name} (${ink}) on ${surface} = ${ratio.toFixed(2)}`);
      }
    }

    assert.ok(
      contrastRatio(preset.colors.onAccent, preset.colors.accent) >= 4.5,
      `${preset.id}: onAccent on accent = ${contrastRatio(preset.colors.onAccent, preset.colors.accent).toFixed(2)}`,
    );
    assert.equal(vars["--accent"], preset.colors.accent);
    assert.equal(vars["--fire"], preset.colors.fire);
    assert.equal(vars["--brass"], preset.colors.brass);
    assert.notEqual(preset.colors.fire, preset.colors.accent, `${preset.id}: fire carries distinct atmosphere hue`);
  }

  assert.equal(findModuleTheme("unknown").id, FIRESIDE_THEME.id);
});

test("deriveAccentPalette produces accessible tinted palettes from arbitrary creator hues", () => {
  for (const hex of ["#ff3b5c", "#2d6cdf", "#19b37d", "#8d5cf6", "#3d2211", "#f4d35e"]) {
    const derived = deriveAccentPalette(hex);
    const overlay = derived.bgOverlay ?? "#221d19";
    assert.ok(contrastRatio(derived.onAccent, derived.accent) >= 4.5, `${hex}: onAccent`);
    assert.ok(contrastRatio(derived.accentInk, overlay) >= 4.5, `${hex}: accentInk on ${overlay}`);
    assert.ok(contrastRatio(derived.brass, overlay) >= 4.5, `${hex}: brass on ${overlay}`);
    assert.ok(contrastRatio(derived.lineControl ?? "#736c63", derived.bgRaisedHover ?? overlay) >= 3, `${hex}: lineControl`);
  }
});

test("presets use distinct tinted obsidian ramps with monotonic elevation and readable controls", () => {
  const color = Object.fromEntries(tokens.color.tokens.map(({ name, value }) => [name, value.night]));
  const custom = { ...FIRESIDE_THEME, colors: deriveAccentPalette("#734ad0") };
  const uniqueRaised = new Set(MODULE_THEME_PRESETS.map((preset) => preset.colors.bgRaised));
  assert.equal(uniqueRaised.size, MODULE_THEME_PRESETS.length, "each preset has its own subtle surface tint");

  for (const theme of [...MODULE_THEME_PRESETS, custom]) {
    const vars = moduleThemeVariables(theme);
    const ordered = ["bg-sunken", "bg-base", "bg-field", "bg-panel", "bg-raised", "bg-overlay", "bg-raised-hover", "bg-chip"];
    let prevLum = -1;

    for (const surface of ordered) {
      const hex = vars[`--${surface}`] ?? color[surface];
      const lum = relativeLuminance(hex);
      assert.ok(lum > prevLum, `${theme.name}: ${surface} (${hex}) must rise monotonically`);
      prevLum = lum;
    }

    assert.ok(
      relativeLuminance(vars["--bg-overlay"] ?? color["bg-overlay"]) < 0.02,
      `${theme.name}: overlay stays deep obsidian`,
    );
    const controlLine = vars["--line-control"] ?? color["line-control"];

    for (const surface of ["bg-base", "bg-panel", "bg-raised", "bg-overlay", "bg-field", "bg-raised-hover"]) {
      const bg = vars[`--${surface}`] ?? color[surface];
      assert.ok(contrastRatio(controlLine, bg) >= 3, `${theme.name}: line-control on ${surface}`);
    }

    assert.equal(vars["--selection"], vars["--accent-line"]);
    assert.match(vars["--shadow-ember"], /var\(--accent\)/);
    assert.match(vars["--focus-ring"], /var\(--bg-base\)/);
    assert.match(vars["--focus-ring"], /var\(--focus\)/);
  }
});

test("only the dark palette ships", () => {
  assert.deepEqual(tokens.color.themes.map(({ id }) => id), ["night"]);

  for (const token of [...tokens.color.tokens, ...tokens.shadow.tokens]) {
    if (token.value instanceof Object) assert.deepEqual(Object.keys(token.value), ["night"], token.name);
  }
});
