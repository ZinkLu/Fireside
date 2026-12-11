import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { APP_MODULES } from "./entities/navigation/modules.ts";

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = join(here, "..", "..", "..", "..");

test("Canonical terminology snapshot stays aligned across registry, glossary, and AGENTS.md", () => {
  assert.equal(APP_MODULES.home.label, "大厅");
  assert.equal(APP_MODULES.worlds.label, "世界");
  assert.equal(APP_MODULES.modules.label, "模组");
  assert.equal(APP_MODULES.rules.label, "规则");
  assert.equal(Object.hasOwn(APP_MODULES, "settings"), false);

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
