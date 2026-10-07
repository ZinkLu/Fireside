import assert from "node:assert/strict";
import { test } from "node:test";
import { readStoryRoute, saveStoryRoute } from "./lastRoute.ts";
const storage = () => { const data = new Map(); return { getItem: (key) => data.get(key) ?? null, setItem: (key, value) => { data.set(key, value); } }; };
test("resume keeps branch and act while separating author and each seat", () => {
  const data = storage(); saveStoryRoute(data, "ch", "author", "/channels/ch/compare?a=a&b=b"); saveStoryRoute(data, "ch", "seat", "/channels/ch/world?tab=entities&entity=e");
  assert.equal(readStoryRoute(data, "ch", "author"), "/channels/ch/compare?a=a&b=b"); assert.equal(readStoryRoute(data, "ch", "seat"), "/channels/ch/world?tab=entities&entity=e");
  assert.equal(readStoryRoute(data, "ch", "other-seat"), "/channels/ch");
});
test("roles cannot recover author pages, other stories, or external URLs", () => {
  const data = storage();
  for (const route of ["/channels/ch/export", "/channels/other/world", "https://other.invalid", "/theatre/ch/../../other"]) { saveStoryRoute(data, "ch", "seat", route); assert.equal(readStoryRoute(data, "ch", "seat"), "/channels/ch"); }
});
