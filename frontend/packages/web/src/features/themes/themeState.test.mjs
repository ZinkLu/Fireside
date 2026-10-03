import assert from "node:assert/strict";
import { test } from "node:test";
import { latestStoryTheme } from "./themeState.ts";

test("a fetch started before save cannot restore an older theme", () => {
  const saved = { channel_id: "story-a", revision: 4 };
  assert.equal(latestStoryTheme(saved, { channel_id: "story-a", revision: 3 }), saved);
});
test("newer shared edits and the first response are accepted", () => {
  const incoming = { channel_id: "story-a", revision: 5 };
  assert.equal(latestStoryTheme({ channel_id: "story-a", revision: 4 }, incoming), incoming);
  assert.equal(latestStoryTheme(undefined, incoming), incoming);
});
test("a high revision from a different story cannot replace the active story", () => {
  const incoming = { channel_id: "story-b", revision: 1 };
  assert.equal(latestStoryTheme({ channel_id: "story-a", revision: 40 }, incoming), incoming);
});
