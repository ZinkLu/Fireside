import assert from "node:assert/strict";
import { test } from "node:test";
import { hasScriptWrapper, preventOrphanMiddleDot } from "./scriptText.ts";

test("script wrappers recognize paired user punctuation without suppressing unmatched punctuation", () => {
  assert.equal(hasScriptWrapper("「雪落无声。」", "speech"), true);
  assert.equal(hasScriptWrapper("  “雪落无声。”  ", "speech"), true);
  assert.equal(hasScriptWrapper('"Fireball!"', "speech"), true);
  assert.equal(hasScriptWrapper("「雪落无声。", "speech"), false);
  assert.equal(hasScriptWrapper("雪落无声。", "speech"), false);
  assert.equal(hasScriptWrapper("（抬起灯笼）", "action"), true);
  assert.equal(hasScriptWrapper("(raises a lantern)", "action"), true);
  assert.equal(hasScriptWrapper("（抬起灯笼", "action"), false);
  assert.equal(preventOrphanMiddleDot("雪夜 · 中庭"), "雪夜\u00a0· 中庭");
});
