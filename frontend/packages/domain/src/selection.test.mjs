import assert from "node:assert/strict";
import { test } from "node:test";
import { captureTextSelection, replaceTextSelection } from "./selection.ts";

test("replacement targets the selected occurrence and rejects any changed source", () => {
  const source = "Go.Go.";
  const selection = captureTextSelection(source, 3, 5);
  assert.equal(replaceTextSelection(source, selection, "Run"), "Go.Run.");
  assert.equal(replaceTextSelection("Up.Go.Go.", selection, "Run"), null);
  assert.equal(replaceTextSelection("Go.Go!", selection, "Run"), null);
});

test("UTF-16 selection preserves full emoji and rejects split or empty ranges", () => {
  assert.deepEqual(captureTextSelection("A🌙B", 1, 3), { text: "A🌙B", start: 1, end: 3 });

  for (const [start, end] of [[1, 2], [2, 3], [-1, 2], [2, 2], [0, 5]]) assert.equal(captureTextSelection("A🌙B", start, end), null);
  assert.equal(captureTextSelection(" \n ", 0, 3), null);
});
