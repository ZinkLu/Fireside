import assert from "node:assert/strict";
import { test } from "node:test";
import { getSchema } from "@tiptap/core";
import { LoroDoc, UndoManager } from "loro-crdt";
import { createDocumentMarkdown, documentExtensions, documentFromMarkdown } from "./documentMarkdown.ts";
import { configureLoroDoc, diffProseMirrorRange, loroToDocumentNode, syncDocumentNodeToLoro } from "./loroExtension.ts";

const loroToMarkdown = (doc) => createDocumentMarkdown().serialize(loroToDocumentNode(doc));

test("Loro document tree round-trips rich nodes, bold document links, tables, source blocks and emoji", () => {
  const source = [
    "# Greyport",
    "",
    "_**Surprise.**_ Bell 🔔 and **[[Harbor|Old harbor]]** with under_score.",
    "",
    "| Location | Count |",
    "| --- | --- |",
    "| [[Bell]] | 3 |",
    "",
    "![Map](map.png)",
    "",
    "```ts",
    "const x = 1;",
    "```",
  ].join("\n");

  const doc = new LoroDoc();
  configureLoroDoc(doc);
  const parsed = documentFromMarkdown(source);
  syncDocumentNodeToLoro(doc, parsed);

  const replica = new LoroDoc();
  configureLoroDoc(replica);
  replica.import(doc.export({ mode: "snapshot" }));

  const tree = loroToDocumentNode(replica);
  assert.deepEqual(tree.content?.map((n) => n.type), ["heading", "paragraph", "table", "sourceBlock", "codeBlock"]);
  const wiki = tree.content?.[1].content?.find((n) => n.type === "wikiReference");
  assert.equal(wiki?.attrs?.target, "Harbor");
  assert.deepEqual(wiki?.marks, [{ type: "bold" }]);
  assert.equal(tree.content?.[3].attrs?.markdown, "![Map](map.png)");

  // Validate against the real ProseMirror schema.
  getSchema(documentExtensions({ history: false })).nodeFromJSON(tree).check();
  assert.match(loroToMarkdown(replica), /\*\*\[\[Harbor\|Old harbor\]\]\*\*/);
  assert.match(loroToMarkdown(replica), /!\[Map\]\(map\.png\)/);
});

test("concurrent Loro edits merge and per-peer UndoManager only reverts its own peer", () => {
  const seed = new LoroDoc();
  seed.setPeerId(1n);
  configureLoroDoc(seed);
  syncDocumentNodeToLoro(seed, documentFromMarkdown("Bell 🔔"));
  const snapshot = seed.export({ mode: "snapshot" });

  const peerA = new LoroDoc();
  const peerB = new LoroDoc();
  configureLoroDoc(peerA);
  configureLoroDoc(peerB);
  peerA.import(snapshot);
  peerB.import(snapshot);

  const undoA = new UndoManager(peerA, { mergeInterval: 0 });
  const vA = peerA.version();
  syncDocumentNodeToLoro(peerA, documentFromMarkdown("Ancient Bell 🔔"));
  const uA = peerA.export({ mode: "update", from: vA });

  const vB = peerB.version();
  syncDocumentNodeToLoro(peerB, documentFromMarkdown("Bell 🔔 rings"));
  const uB = peerB.export({ mode: "update", from: vB });

  peerA.import(uB);
  peerB.import(uA);
  assert.equal(loroToMarkdown(peerA), "Ancient Bell 🔔 rings");
  assert.equal(loroToMarkdown(peerB), "Ancient Bell 🔔 rings");

  // Peer A undoes its own insertion while keeping Peer B's concurrent insertion.
  assert.equal(undoA.canUndo(), true);
  undoA.undo();
  assert.equal(loroToMarkdown(peerA), "Bell 🔔 rings");
});

test("diffProseMirrorRange preserves repeated suffix characters on insertion and deletion", () => {
  const schema = getSchema(documentExtensions({ history: false }));
  const shortDoc = schema.nodeFromJSON(documentFromMarkdown("雾港"));
  const longDoc = schema.nodeFromJSON(documentFromMarkdown("雾港灰港"));

  const ins = diffProseMirrorRange(shortDoc, longDoc);
  assert.ok(ins);
  assert.deepEqual(shortDoc.replace(ins.from, ins.oldEnd, longDoc.slice(ins.from, ins.newEnd)).toJSON(), longDoc.toJSON());

  const del = diffProseMirrorRange(longDoc, shortDoc);
  assert.ok(del);
  assert.deepEqual(longDoc.replace(del.from, del.oldEnd, shortDoc.slice(del.from, del.newEnd)).toJSON(), shortDoc.toJSON());
});

test("Loro preserves bound entityId attributes on wikiReference nodes", () => {
  const doc = new LoroDoc();
  configureLoroDoc(doc);
  syncDocumentNodeToLoro(doc, {
    type: "doc",
    content: [
      {
        type: "paragraph",
        content: [
          {
            type: "wikiReference",
            attrs: { entityId: "ent_map_1", target: "Chapter 1/Map" },
            content: [{ type: "text", text: "Map" }],
            marks: [{ type: "bold" }],
          },
        ],
      },
    ],
  });
  const replica = new LoroDoc();
  configureLoroDoc(replica);
  replica.import(doc.export({ mode: "snapshot" }));
  const node = loroToDocumentNode(replica).content?.[0].content?.[0];
  assert.equal(node?.type, "wikiReference");
  assert.equal(node?.attrs?.entityId, "ent_map_1");
  assert.equal(node?.attrs?.target, "Chapter 1/Map");
  assert.deepEqual(node?.marks, [{ type: "bold" }]);
  assert.equal(loroToMarkdown(replica), "**[[Chapter 1/Map]]**");
});
