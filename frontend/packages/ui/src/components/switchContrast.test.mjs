import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { MODULE_THEME_PRESETS, contrastRatio, moduleThemeVariables, relativeLuminance } from "@fireside/theme";

const tokens = JSON.parse(await readFile(new URL("../../../theme/tokens.json", import.meta.url), "utf8"));
const nightColor = Object.fromEntries(tokens.color.tokens.map((t) => [t.name, t.value.night]));

test(".fs-switch uses muted text-3 thumb when off and accent track with on-accent thumb when on", async () => {
  const css = await readFile(new URL("../styles/controls.css", import.meta.url), "utf8");

  assert.match(css, /\.fs-switch__track::before\s*\{[^}]*background:\s*var\(--text-3\)/);
  assert.doesNotMatch(css, /\.fs-switch__track::before\s*\{[^}]*background:\s*var\(--bg-inverse\)/);
  assert.match(css, /\.fs-switch\[aria-checked="true"\]\s+\.fs-switch__track\s*\{[^}]*background:\s*var\(--accent\)/);
  assert.match(css, /:where\(\.fs-switch\)\[aria-checked="true"\]\s+\.fs-switch__track::before\s*\{[^}]*background:\s*var\(--on-accent\)/);
});

test(".fs-switch off and on states maintain accessible contrast and clear visual separation across every theme preset", () => {
  for (const preset of MODULE_THEME_PRESETS) {
    const vars = moduleThemeVariables(preset);
    const offTrack = vars["--bg-chip"] ?? nightColor["bg-chip"];
    const offThumb = vars["--text-3"] ?? nightColor["text-3"];
    const onTrack = vars["--accent"] ?? nightColor.accent;
    const onThumb = vars["--on-accent"] ?? nightColor["on-accent"];

    const offContrast = contrastRatio(offThumb, offTrack);
    const onContrast = contrastRatio(onThumb, onTrack);
    const trackSeparation = contrastRatio(onTrack, offTrack);

    assert.ok(offContrast >= 3.0, `${preset.id}: off thumb on off track (${offContrast.toFixed(2)}) must stay discernible (>= 3.0)`);
    assert.ok(onContrast >= 4.5, `${preset.id}: on thumb on accent track (${onContrast.toFixed(2)}) must meet WCAG AA (>= 4.5)`);
    assert.ok(trackSeparation >= 4.0, `${preset.id}: on track vs off track (${trackSeparation.toFixed(2)}) must be unmistakably distinct`);
    assert.ok(
      relativeLuminance(offThumb) < relativeLuminance(nightColor["bg-inverse"]),
      `${preset.id}: off thumb must stay visually subdued compared to bg-inverse`,
    );
  }
});
