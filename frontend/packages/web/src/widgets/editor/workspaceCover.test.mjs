import assert from "node:assert/strict";
import { test } from "node:test";
import {
  computeWorkspaceCoverStats,
  firstReadableDocument,
  resolveRuleDefaultDocumentId,
  resolveRuleInitialDocument,
  ruleVersionPositionKey,
} from "./workspaceCover.ts";

const sampleDocs = [
  { id: "doc_overview", name: "Core Rules", doc_type: "text", aliases: [], source: null },
  { id: "doc_combat", name: "Combat", doc_type: "text", aliases: [], source: null },
  { id: "doc_spell", name: "Fireball", doc_type: "spell", aliases: [], source: { snapshot_id: "s1", document_id: "d1", overridden: false } },
  { id: "doc_hero", name: "Mara", doc_type: "character", aliases: [], source: null, meta: { seat: "player" } },
];

const sampleTree = [
  { id: "fld_play", kind: "folder", name: "Playing the Game", parent_id: null },
  { id: "doc_combat", kind: "file", name: "", parent_id: "fld_play" },
  { id: "doc_overview", kind: "file", name: "", parent_id: null },
  { id: "doc_spell", kind: "file", name: "", parent_id: null },
];

test("a rule without a designated landing document falls back to its first readable entry", () => {
  assert.equal(resolveRuleDefaultDocumentId({ system: "dnd5e_srd", world_id: "w1", active_snapshot_id: "snap_1" }), null);
  assert.equal(resolveRuleDefaultDocumentId(null), null);
});

test("ruleVersionPositionKey scopes rule reading memory to active snapshot version", () => {
  assert.equal(ruleVersionPositionKey("w_rule", "snap_v2"), "w_rule@snap_v2");
  assert.equal(ruleVersionPositionKey("w_rule", null), "w_rule");
  assert.equal(ruleVersionPositionKey("w_rule", "  "), "w_rule");
});

test("firstReadableDocument walks tree depth-first and skips missing or cyclic nodes", () => {
  assert.equal(firstReadableDocument(sampleTree, sampleDocs)?.id, "doc_combat");

  const rootFirstTree = [
    { id: "doc_overview", kind: "file", name: "", parent_id: null },
    { id: "fld_play", kind: "folder", name: "Playing", parent_id: null },
    { id: "doc_combat", kind: "file", name: "", parent_id: "fld_play" },
  ];

  assert.equal(firstReadableDocument(rootFirstTree, sampleDocs)?.id, "doc_overview");
  assert.equal(firstReadableDocument([], sampleDocs)?.id, "doc_overview");
  assert.equal(firstReadableDocument(sampleTree, []), null);
});

test("resolveRuleInitialDocument follows link -> last_read -> default -> first_readable -> null", () => {
  // 1. Direct link wins over everything.
  assert.deepEqual(
    resolveRuleInitialDocument({
      requestedDocId: "doc_spell",
      lastReadDocId: "doc_overview",
      defaultDocumentId: "doc_combat",
      tree: sampleTree,
      docs: sampleDocs,
    }),
    { id: "doc_spell", source: "link" },
  );

  // 2. Invalid direct link falls back to last-read readable doc.
  assert.deepEqual(
    resolveRuleInitialDocument({
      requestedDocId: "deleted_id",
      lastReadDocId: "doc_overview",
      defaultDocumentId: "doc_combat",
      tree: sampleTree,
      docs: sampleDocs,
    }),
    { id: "doc_overview", source: "last_read" },
  );

  // 3. When neither link nor last-read is readable, reserved default_document_id tier takes effect.
  assert.deepEqual(
    resolveRuleInitialDocument({
      requestedDocId: null,
      lastReadDocId: "stale_id",
      defaultDocumentId: "doc_overview",
      tree: sampleTree,
      docs: sampleDocs,
    }),
    { id: "doc_overview", source: "default" },
  );

  // 4. Degraded path (defaultDocumentId === null): falls back to first readable doc in tree.
  assert.deepEqual(
    resolveRuleInitialDocument({
      requestedDocId: null,
      lastReadDocId: null,
      defaultDocumentId: null,
      tree: sampleTree,
      docs: sampleDocs,
    }),
    { id: "doc_combat", source: "first_readable" },
  );

  // 5. Empty directory returns null so the workspace cover renders.
  assert.equal(
    resolveRuleInitialDocument({
      requestedDocId: "doc_spell",
      lastReadDocId: "doc_overview",
      defaultDocumentId: "doc_combat",
      tree: [],
      docs: [],
    }),
    null,
  );
});

test("computeWorkspaceCoverStats derives exact counts from directory, tree, and schema without fetching bodies", () => {
  const schema = {
    system: "dnd5e_srd",
    title: "D&D SRD",
    doc_types: [
      { key: "text", label: "正文", icon: "file", default_folder: "", properties: [] },
      { key: "character", label: "人物", icon: "user", default_folder: "", properties: [] },
      { key: "spell", label: "法术", icon: "spark", default_folder: "Spells", properties: [] },
      { key: "monster", label: "怪物", icon: "flag", default_folder: "Monsters", properties: [] },
    ],
  };

  const stats = computeWorkspaceCoverStats(sampleDocs, sampleTree, schema);
  assert.equal(stats.documentCount, 4);
  assert.equal(stats.folderCount, 1);
  assert.equal(stats.referenceCount, 1);
  assert.equal(stats.schemaTypeCount, 4);
  assert.equal(stats.castCount, 1);
  assert.deepEqual([...stats.typeBreakdown].sort((a, b) => a.key.localeCompare(b.key)), [
    { key: "character", label: "人物", count: 1 },
    { key: "spell", label: "法术", count: 1 },
    { key: "text", label: "正文", count: 2 },
  ]);
});
