import assert from "node:assert/strict";
import { test } from "node:test";
import { followScrollIntent } from "./followScrollState.ts";

const at = (top, scrollHeight = 1000, clientHeight = 400) => ({ top, gap: scrollHeight - clientHeight - top, clientHeight, scrollHeight });

test("follow scroll distinguishes a reader moving up from browser clamping", () => {
  assert.equal(followScrollIntent(at(500), at(420), 96), "away");
  assert.equal(followScrollIntent(at(500), at(200, 700), 96), "none");
  assert.equal(followScrollIntent(at(500), at(240, 1000, 660), 96), "none");
});

test("follow scroll resumes only at the bottom or on a downward approach", () => {
  assert.equal(followScrollIntent(at(500), at(550), 96), "follow");
  assert.equal(followScrollIntent(at(300), at(320), 96), "none");
  assert.equal(followScrollIntent(at(500), at(600), 96), "follow");
});
