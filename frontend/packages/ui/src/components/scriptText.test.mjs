import assert from "node:assert/strict";
import { test } from "node:test";
import { hasScriptWrapper, preventOrphanMiddleDot, stripOuterScriptWrapper } from "./scriptText.ts";

test("script wrappers recognize paired user punctuation without suppressing unmatched punctuation", () => {
  assert.equal(hasScriptWrapper("「雪落无声。」", "speech"), true);
  assert.equal(hasScriptWrapper("  “雪落无声。”  ", "speech"), true);
  assert.equal(hasScriptWrapper('"Fireball!"', "speech"), true);
  assert.equal(hasScriptWrapper("「雪落无声。", "speech"), false);
  assert.equal(hasScriptWrapper("雪落无声。", "speech"), false);
  assert.equal(hasScriptWrapper("（抬起灯笼）", "action"), true);
  assert.equal(hasScriptWrapper("(raises a lantern)", "action"), true);
  assert.equal(hasScriptWrapper("（抬起灯笼", "action"), false);
  assert.equal(stripOuterScriptWrapper("「第一段。\n\n第二段。」", "speech"), "第一段。\n\n第二段。");
  assert.equal(stripOuterScriptWrapper("（先收剑。\n\n再拱手。）", "action"), "先收剑。\n\n再拱手。");
  assert.equal(stripOuterScriptWrapper("「未闭合", "speech"), "「未闭合");
  assert.equal(preventOrphanMiddleDot("雪夜 · 中庭"), "雪夜\u00a0· 中庭");
});
