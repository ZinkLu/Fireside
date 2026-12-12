import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";

test("EmptyState supports quiet/invite tones, hint, and single action props", async () => {
  const source = await readFile(new URL("./EmptyState.tsx", import.meta.url), "utf8");
  const css = await readFile(new URL("../styles/page.css", import.meta.url), "utf8");

  assert.match(source, /export type EmptyStateTone = "quiet" \| "invite"/);
  assert.match(source, /tone\?: EmptyStateTone/);
  assert.match(source, /hint\?: ReactNode/);
  assert.match(source, /action\?: ReactNode/);
  assert.match(source, /data-tone=\{tone\}/);
  assert.match(source, /size=\{24\}/);

  assert.match(css, /\.empty-state--invite\s+\.empty-state-title\s*\{[^}]*font:\s*var\(--type-title\)/);
  assert.match(css, /\.empty-state--invite\s+\.empty-state-hint\s*\{[^}]*color:\s*var\(--text-2\)[^}]*font:\s*var\(--type-body\)/);
  assert.match(css, /\.empty-state--quiet\s*\{/);
});
