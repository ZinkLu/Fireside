import assert from "node:assert/strict";
import test from "node:test";

import { exportEntryMarkdown } from "./entryMarkdownExport.ts";

const metadataOf = (exported) => Object.fromEntries(exported.split("\n---\n")[0].split("\n").slice(1).map((line) => {
  const colon = line.indexOf(": ");

  return [line.slice(0, colon), JSON.parse(line.slice(colon + 2))];
}));

test("Markdown export keeps typed properties in YAML front matter", () => {
  const entry = { name: "Rainport: \"Old Town\"", doc_type: "character", summary: "A port", avatar_ref: null, aliases: "Old Port、South Port", body_markdown: "## Rain season\n\nWait for the [[Ferry]].", attributes: { tags: ["coast", "autumn"] } };
  const exported = exportEntryMarkdown(entry);
  assert.deepEqual(metadataOf(exported), { name: entry.name, type: "character", summary: "A port", aliases: ["Old Port", "South Port"], attributes: entry.attributes });
  assert.ok(exported.endsWith("## Rain season\n\nWait for the [[Ferry]].\n"));
});

test("Markdown export writes the seat of a seated character into typed metadata", () => {
  const entry = { name: "Mara", doc_type: "character", summary: "A watch officer", avatar_ref: "med_1", aliases: "", body_markdown: "Keeps the key.", attributes: {}, meta: { seat: "npc" } };
  const exported = exportEntryMarkdown(entry);
  assert.deepEqual(metadataOf(exported), { name: "Mara", type: "character", summary: "A watch officer", aliases: [], attributes: {}, avatar_ref: "med_1", meta: { seat: "npc" } });
});

test("Markdown export omits metadata of documents that do not sit", () => {
  const entry = { name: "Tower", doc_type: "text", summary: "", avatar_ref: null, aliases: "", body_markdown: "A tower.", attributes: {}, meta: null };
  assert.deepEqual(metadataOf(exportEntryMarkdown(entry)), { name: "Tower", type: "text", summary: "", aliases: [], attributes: {} });
});
