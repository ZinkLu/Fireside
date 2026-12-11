import assert from "node:assert/strict";
import { test } from "node:test";
import {
  formatCalcPayload,
  formatStateValue,
  groupStateRuns,
  stateDirectionOf,
} from "./storyItemsModel.ts";

test("formatStateValue handles primitives, objects, long text, and malformed values safely", () => {
  assert.equal(formatStateValue(null), null);
  assert.equal(formatStateValue(undefined), null);
  assert.equal(formatStateValue("   "), null);
  assert.deepEqual(formatStateValue(24), { text: "24" });
  assert.deepEqual(formatStateValue(Number.NaN), { text: "—" });
  assert.deepEqual(formatStateValue(true), { text: "是" });
  assert.deepEqual(formatStateValue(false), { text: "否" });
  assert.deepEqual(formatStateValue(" 警觉 "), { text: "警觉" });
  assert.deepEqual(formatStateValue({ hp: 24 }), { text: '{"hp":24}' });

  const longText = "甲".repeat(90);
  const clipped = formatStateValue(longText);
  assert.ok(clipped);
  assert.equal(clipped.full, longText);
  assert.ok(clipped.text.endsWith("…"));
  assert.ok(clipped.text.length <= 72);

  // Circular reference does not throw.
  const circular = {};
  circular.self = circular;
  assert.deepEqual(formatStateValue(circular), { text: "—" });
  assert.equal(formatCalcPayload(circular), "—");
});

test("stateDirectionOf compares only finite numbers", () => {
  assert.equal(stateDirectionOf(28, 24), "down");
  assert.equal(stateDirectionOf(1, 2), "up");
  assert.equal(stateDirectionOf(10, 10), "neutral");
  assert.equal(stateDirectionOf("28", 24), "neutral");
  assert.equal(stateDirectionOf(null, 24), "neutral");
  assert.equal(stateDirectionOf(Number.NaN, 10), "neutral");
  assert.equal(stateDirectionOf(10, Number.POSITIVE_INFINITY), "neutral");
});

test("groupStateRuns clusters consecutive state items and preserves original indices", () => {
  const items = [
    { id: "a", kind: "narration" },
    { id: "s1", kind: "state" },
    { id: "s2", kind: "state" },
    { id: "b", kind: "speech" },
    { id: "s3", kind: "state" },
  ];

  const runs = groupStateRuns(items, (item) => item.kind === "state");
  assert.deepEqual(
    runs.map((run) => run.kind === "single"
      ? ["single", run.item.id, run.index]
      : ["states", run.items.map((entry) => [entry.item.id, entry.index])]),
    [
      ["single", "a", 0],
      ["states", [["s1", 1], ["s2", 2]]],
      ["single", "b", 3],
      ["states", [["s3", 4]]],
    ],
  );
});
