import assert from "node:assert/strict";
import test from "node:test";
import { resolveWikiLink, selectionActionPosition, wikiSpans } from "./wiki.ts";

const entries = [
  { id: "ent_1", world_id: "wld_1", name: "灰港", aliases: ["旧港"] },
  { id: "ent_2", world_id: "wld_2", name: "异世界", aliases: [] },
  { id: "ent_3", world_id: "wld_1", name: "旧城", aliases: [], status: "archived" },
];
test("Wiki links are explicit, render aliases and Markdown links, and leave code and plain matches alone", () => {
  const parts = wikiSpans("灰港 [[灰港|港口]] [旧港](wiki:ent_1) `[[灰港]]` **背景** \\[[灰港]]");
  assert.equal(parts.filter((p) => p.kind === "link").length, 2);
  assert.deepEqual(parts[1], { kind: "link", target: "wiki:灰港", text: "港口" });
  assert.ok(parts.some((p) => p.kind === "code" && p.text === "[[灰港]]"));
});
test("Wiki resolution respects world, visibility, ambiguous names, invalid encodings and safe URL schemes", () => {
  for (const target of ["wiki:ent_1", "wiki:旧港", "wiki:%E7%81%B0%E6%B8%AF", "/worlds/wld_1?entity=ent_1"]) assert.deepEqual(resolveWikiLink(target, "wld_1", entries), { kind: "entry", id: "ent_1" });
  for (const target of ["wiki:ent_2", "wiki:旧城", "wiki:%", "wiki:", "/worlds/wld_2?entity=ent_1", "javascript:alert(1)", "data:text/html,test", "//example.org"]) assert.deepEqual(resolveWikiLink(target, "wld_1", entries), { kind: "missing" });
  assert.equal(resolveWikiLink("wiki:灰港", "wld_1", [...entries, { ...entries[0], id: "duplicate" }]).kind, "missing");
  assert.equal(resolveWikiLink("https://example.org/wiki", "wld_1", entries).kind, "external");
});
test("Selection action remains beside the pointer and inside narrow and wide screens", () => {
  for (const [width, height] of [[390, 844], [1280, 800]]) for (const [x, y] of [[0, 0], [width, height], [width / 2, height / 2]]) {
    const p = selectionActionPosition(x, y, width, height);
    assert.ok(p.left >= 8 && p.top >= 8 && p.left + 148 <= width - 8 && p.top + 40 <= height - 8);
  }
});
