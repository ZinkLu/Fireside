import assert from "node:assert/strict";
import { test } from "node:test";
import { formatModuleVersionTitle } from "./versionLabel.ts";

test("formatModuleVersionTitle omits empty labels and preserves custom labels verbatim", () => {
  assert.equal(formatModuleVersionTitle({ number: 1, label: "" }), "第 1 版");
  assert.equal(formatModuleVersionTitle({ number: 2, label: "   " }), "第 2 版");
  assert.equal(formatModuleVersionTitle({ number: 3, label: "第 3 版" }), "第 3 版");
  assert.equal(formatModuleVersionTitle({ number: 2, label: "第一次试玩后修订" }), "第 2 版 · 第一次试玩后修订");
  assert.equal(formatModuleVersionTitle({ number: 1, label: "Sample" }), "第 1 版 · Sample");
  assert.equal(formatModuleVersionTitle({ number: 1, label: "Version 1" }), "第 1 版 · Version 1");
});
