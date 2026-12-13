import assert from "node:assert/strict";
import { test } from "node:test";
import { expandTrayDice, parseDiceFaces, rollBasisText, rollConditionText, rollVerdictOf } from "./rollCheckModel.ts";

test("parseDiceFaces detects uniform die sides and falls back on mixed formulas", () => {
  assert.deepEqual(parseDiceFaces("1d20+4", [14]), { sides: 20, faces: [14] });
  assert.deepEqual(parseDiceFaces("2d8+3", [6, 5]), { sides: 8, faces: [6, 5] });
  assert.deepEqual(parseDiceFaces("1d8+1d4", [5, 3]), { sides: 0, faces: [5, 3] });
});

test("rollVerdictOf classifies success, fail, criticals and neutral checks", () => {
  assert.deepEqual(rollVerdictOf({ formula: "1d20+3", dice: [20], success: true }), { outcome: "crit-success", label: "大成功" });
  assert.deepEqual(rollVerdictOf({ formula: "1d20+3", dice: [1], success: false }), { outcome: "crit-fail", label: "大失败" });
  assert.deepEqual(rollVerdictOf({ formula: "1d20+3", dice: [14], success: true }), { outcome: "success", label: "成功" });
  assert.deepEqual(rollVerdictOf({ formula: "1d20+3", dice: [6], success: false }), { outcome: "fail", label: "失败" });
  assert.deepEqual(rollVerdictOf({ formula: "2d8+3", dice: [6, 5], success: null }), { outcome: "neutral", label: null });
});

test("rollConditionText formats every comparator cleanly", () => {
  assert.equal(rollConditionText(13, ">="), "掷出 13 或以上即成功");
  assert.equal(rollConditionText(8, "<="), "掷出 8 或以下即成功");
  assert.equal(rollConditionText(10, ">"), "掷出大于 10 即成功");
  assert.equal(rollConditionText(5, "<"), "掷出小于 5 即成功");
  assert.equal(rollConditionText(null, ">="), null);
});

test("expandTrayDice expands standard polyhedra, d100 percentile pairs, mixed pools, and exotic tokens", () => {
  assert.deepEqual(expandTrayDice("1d4+2", [3]), [{ kind: "D4", sides: 4, value: 3 }]);
  assert.deepEqual(expandTrayDice("1d12+1", [11]), [{ kind: "D12", sides: 12, value: 11 }]);
  assert.deepEqual(expandTrayDice("1d100", [47]), [
    { kind: "D10T", sides: 100, value: 4, secondaryTint: true },
    { kind: "D10U", sides: 100, value: 7 },
  ]);
  assert.deepEqual(expandTrayDice("1d100", [100]), [
    { kind: "D10T", sides: 100, value: 0, secondaryTint: true },
    { kind: "D10U", sides: 100, value: 0 },
  ]);
  assert.deepEqual(expandTrayDice("1d20+1d4", [16, 3]), [
    { kind: "D20", sides: 20, value: 16 },
    { kind: "D4", sides: 4, value: 3 },
  ]);
  assert.deepEqual(expandTrayDice("1d7+1", [5]), [
    { kind: "TOKEN", sides: 7, value: 5 },
  ]);
  assert.deepEqual(expandTrayDice("2d6+2"), [
    { kind: "D6", sides: 6, value: null },
    { kind: "D6", sides: 6, value: null },
  ]);
});

test("rollBasisText keeps a recorded derivation on one quiet line and drops empty ones", () => {
  assert.equal(rollBasisText("WIS 13 (+1) + proficiency 2, Perception trained"), "WIS 13 (+1) + proficiency 2, Perception trained");
  assert.equal(rollBasisText("  敏捷 16（+3）\n+ 熟练 2  "), "敏捷 16（+3） + 熟练 2");
  // Rows stored before the derivation was recorded omit it entirely.
  assert.equal(rollBasisText(undefined), undefined);
  assert.equal(rollBasisText(null), undefined);
  assert.equal(rollBasisText(" \n "), undefined);
});
