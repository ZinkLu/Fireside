import assert from "node:assert/strict";
import { test } from "node:test";
import { getSchema } from "@tiptap/core";
import { AllSelection, EditorState, NodeSelection, TextSelection } from "@tiptap/pm/state";
import { documentNode } from "@fireside/domain/document";
import { blockInsertion, emptyTable } from "./documentFormat.ts";
import { createDocumentMarkdown, documentExtensions, documentFromMarkdown, shouldParsePastedMarkdown } from "./documentMarkdown.ts";

const schema = getSchema(documentExtensions());
const paragraph = (text) => text ? { type: "paragraph", content: [{ type: "text", text }] } : { type: "paragraph" };
const list = { type: "bulletList", content: [{ type: "listItem", content: [paragraph("Item")] }] };
const page = schema.nodeFromJSON({ type: "doc", content: [paragraph("First paragraph about the harbor"), list, paragraph(""), { type: "horizontalRule" }, paragraph("Last paragraph")] });
const starts = [];

page.forEach((_node, offset) => { starts.push(offset); });

const end = (index) => starts[index] + page.child(index).nodeSize;
const at = (selection) => blockInsertion(EditorState.create({ doc: page, selection }));

test("an inserted block goes below the block holding the selection and never replaces selected text", () => {
  assert.deepEqual(at(TextSelection.create(page, 3, 6)), { from: end(0), to: end(0) });
  assert.deepEqual(at(TextSelection.create(page, 2)), { from: end(0), to: end(0) });
});

test("inside a list the block goes below the whole list, not into the item", () => {
  assert.deepEqual(at(TextSelection.create(page, starts[1] + 4)), { from: end(1), to: end(1) });
});

test("an empty top-level paragraph is the place itself", () => {
  assert.deepEqual(at(TextSelection.create(page, starts[2] + 1)), { from: starts[2], to: end(2) });
});

test("a selected block or the whole document gets the block after it", () => {
  assert.deepEqual(at(NodeSelection.create(page, starts[3])), { from: end(3), to: end(3) });
  assert.deepEqual(at(new AllSelection(page)), { from: page.content.size, to: page.content.size });
});

test("the new table fits the schema, has a header row, and survives the Markdown exchange", () => {
  const document = schema.nodeFromJSON({ type: "doc", content: [emptyTable()] });
  document.check();
  const table = document.child(0);
  assert.equal(table.childCount, 3);
  table.forEach((row, _offset, index) => {
    assert.equal(row.childCount, 3);
    row.forEach((cell) => { assert.equal(cell.type.name, index === 0 ? "tableHeader" : "tableCell"); });
  });
  const manager = createDocumentMarkdown();
  const filled = schema.nodeFromJSON({ type: "doc", content: [{ ...emptyTable(), content: emptyTable().content.map((row, index) => ({ ...row, content: row.content.map((cell, column) => ({ ...cell, content: [paragraph(`${String(index)}-${String(column)}`)] })) })) }] });
  const markdown = manager.serialize(filled.toJSON());
  assert.match(markdown, /\| 0-0 +\| 0-1 +\| 0-2 +\|/);
  // The editor holds parsed content with the schema's default cell attributes.
  assert.deepEqual(documentNode(schema.nodeFromJSON(manager.parse(markdown)).toJSON()), documentNode(filled.toJSON()));
});

test("standalone body asset images isolate into sourceBlock, preserve wikilinks, and trigger paste parsing", () => {
  const markdown = "Meet [[Mara]] at the inn.\n\n![Snow night](asset:med_snow_01)\n\nLeave via [[Harbor]].";
  const parsed = documentFromMarkdown(markdown);
  assert.deepEqual(parsed.content?.map((node) => node.type), ["paragraph", "sourceBlock", "paragraph"]);
  assert.equal(parsed.content?.[1]?.attrs?.markdown, "![Snow night](asset:med_snow_01)");

  const manager = createDocumentMarkdown();
  const roundTrip = manager.serialize(schema.nodeFromJSON(parsed).toJSON());
  assert.match(roundTrip, /\[\[Mara\]\]/);
  assert.match(roundTrip, /!\[Snow night\]\(asset:med_snow_01\)/);
  assert.match(roundTrip, /\[\[Harbor\]\]/);

  assert.equal(shouldParsePastedMarkdown("![Snow night](asset:med_snow_01)"), true);
  assert.equal(shouldParsePastedMarkdown("Inline ![Snow](asset:med_snow_01)"), false);
});
