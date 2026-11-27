import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { APP_MODULES, GLOBAL_SETTINGS_SECTIONS } from "./shared/modules.ts";

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = join(here, "..", "..", "..", "..");

test("Canonical terminology snapshot stays aligned across registry, glossary, and AGENTS.md", () => {
  assert.equal(APP_MODULES.home.label, "大厅");
  assert.equal(APP_MODULES.worlds.label, "世界");
  assert.equal(APP_MODULES.modules.label, "模组");
  assert.equal(APP_MODULES.rules.label, "规则");
  assert.equal(APP_MODULES.settings.label, "设置");

  assert.equal(GLOBAL_SETTINGS_SECTIONS.services.group, "模型与智能体");
  assert.equal(GLOBAL_SETTINGS_SECTIONS.models.group, "模型与智能体");
  assert.equal(GLOBAL_SETTINGS_SECTIONS.catalog.group, "模型与智能体");
  assert.equal(GLOBAL_SETTINGS_SECTIONS.agents.group, "模型与智能体");
  assert.equal(GLOBAL_SETTINGS_SECTIONS.security.group, "通用");
  assert.equal(GLOBAL_SETTINGS_SECTIONS.security.label, "安全");

  const glossary = JSON.parse(readFileSync(join(here, "shared", "i18n", "glossary.json"), "utf8"));

  for (const retiredTerm of ["AI 当 GM", "人当 GM", "随包样例", "随包示例", "内置样例", "我的牌桌", "我的局", "暂无"]) {
    assert.ok(Object.hasOwn(glossary.retired, retiredTerm), `glossary.json should retire "${retiredTerm}"`);
  }

  assert.equal(Object.hasOwn(glossary.retired, "大厅"), false, "glossary.json should not retire 大厅");
  assert.equal(glossary.retired["我的牌桌"], "大厅");
  assert.equal(glossary.retired["我的局"], "大厅");
  assert.equal(glossary.retired["书房"], "大厅");

  // The glossary of record lives in AGENTS.md (moved from README.md in #46);
  // glossary.json and glossaryScan.test.mjs remain the UI-side enforcement.
  const readme = readFileSync(join(repoRoot, "AGENTS.md"), "utf8");
  assert.match(readme, /^## UI terminology/m);
  assert.ok(readme.includes("AI 主持 / 真人主持"));
  assert.ok(readme.includes("示例模组"));
  assert.ok(readme.includes("炉边"));
  assert.ok(readme.includes("大厅"));
  assert.ok(readme.includes("最近对局"));
});

test("Settings section nav group does not apply uppercase transform or wide letter-spacing to Chinese headings", () => {
  const css = readFileSync(join(repoRoot, "frontend", "packages", "ui", "src", "styles", "section-nav.css"), "utf8");
  assert.match(css, /\.settings-nav-group\s*\{[^}]*letter-spacing:\s*0/);
  assert.match(css, /\.settings-nav-group\s*\{[^}]*text-transform:\s*none/);
});
