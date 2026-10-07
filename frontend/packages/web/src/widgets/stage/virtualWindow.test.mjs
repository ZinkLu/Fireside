import assert from "node:assert/strict";
import { test } from "node:test";
import { eventWindow } from "./virtualWindow.ts";
test("5000 events mount a bounded window at either end and in the middle", () => {
  const heights = Array.from({ length: 5000 }, (_, i) => 80 + i % 4 * 20);
  for (const top of [0, 250000, 549400]) {
    const result = eventWindow(heights, top, 600);
    assert.ok(result.end - result.start <= 18);
    assert.equal(result.before + result.after + heights.slice(result.start, result.end).reduce((a, b) => a + b, 0), heights.reduce((a, b) => a + b, 0));
  }
});
test("long paragraphs keep their measured height and empty manuscripts stay empty", () => {
  assert.deepEqual(eventWindow([], 0, 500), { start: 0, end: 0, before: 0, after: 0 });
  const result = eventWindow([4000, 100, 200], 3800, 300, 0);
  assert.equal(result.start, 0); assert.equal(result.end, 2);
});
