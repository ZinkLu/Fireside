import assert from "node:assert/strict";
import { test } from "node:test";
import { boundaryChoice, matchChoice, moveChoice } from "./choiceNavigation.ts";

const choices = [
  { label: "默认" },
  { label: "不可选", disabled: true },
  { label: "Alpha" },
  { label: "Another" },
  { label: "张三" },
];

test("keyboard navigation skips disabled choices and wraps in both directions", () => {
  assert.equal(moveChoice(choices, 0, 1), 2);
  assert.equal(moveChoice(choices, 2, -1), 0);
  assert.equal(moveChoice(choices, 4, 1), 0);
  assert.equal(moveChoice(choices, 0, -1), 4);
});

test("opening with no active choice selects the correct boundary", () => {
  assert.equal(moveChoice(choices, -1, 1), 0);
  assert.equal(moveChoice(choices, -1, -1), 4);
  assert.equal(boundaryChoice([{ label: "禁用", disabled: true }, ...choices]), 1);
  assert.equal(boundaryChoice([...choices, { label: "禁用", disabled: true }], true), 4);
});

test("no enabled choices returns no active option", () => {
  assert.equal(moveChoice([], -1, 1), -1);
  assert.equal(boundaryChoice([{ label: "禁用", disabled: true }]), -1);
  assert.equal(boundaryChoice([{ label: "禁用", disabled: true }], true), -1);
});

test("typeahead cycles matches, supports Chinese text, and skips unavailable choices", () => {
  assert.equal(matchChoice(choices, "a", -1), 2);
  assert.equal(matchChoice(choices, "A", 2), 3);
  assert.equal(matchChoice(choices, "A", 3), 2);
  assert.equal(matchChoice(choices, "张", -1), 4);
  assert.equal(matchChoice(choices, "不可", -1), -1);
  assert.equal(matchChoice(choices, "未知", -1), -1);
});
