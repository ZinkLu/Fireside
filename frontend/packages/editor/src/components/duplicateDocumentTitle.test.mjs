import assert from "node:assert/strict";
import { test } from "node:test";
import { getSchema } from "@tiptap/core";
import { documentExtensions, documentFromMarkdown } from "./documentMarkdown.ts";
import { documentTitleDecorations } from "./duplicateDocumentTitle.ts";

const schema = getSchema(documentExtensions());
const doc = (markdown) => schema.nodeFromJSON(documentFromMarkdown(markdown));

test("only a first level-one heading is decorated when title folding is active", () => {
  const source = doc("# Core Rules\n\nBody.");
  const decorations = documentTitleDecorations(source, true);
  assert.equal(decorations.find().length, 1);
  assert.equal(decorations.find()[0].type.attrs.class, "fs-document-duplicate-title");
  assert.equal(documentTitleDecorations(source, false).find().length, 0);
  assert.equal(documentTitleDecorations(doc("## Core Rules\n\nBody."), true).find().length, 0);
  assert.equal(documentTitleDecorations(doc("Body.\n\n# Core Rules"), true).find().length, 0);
});
