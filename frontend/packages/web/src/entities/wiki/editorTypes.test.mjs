import assert from "node:assert/strict";
import { test } from "node:test";
import {
  applyTreeMove,
  ancestorsOf,
  descendantsOf,
  folderPathOf,
  inferNewDocType,
  reconcileTree,
  uniqueEntityName,
} from "./editorTypes.ts";

const TEXT = { key: "text", label: "Text", icon: "file", default_folder: "", aliases: [], properties: [] };
const CHARACTER = { ...TEXT, key: "character", label: "Characters", default_folder: "Characters" };
const ITEM = { ...TEXT, key: "item", label: "Item" };
const RULE_SCHEMA = {
  system: "test_rules",
  title: "Test rules",
  doc_types: [
    TEXT,
    { ...CHARACTER, from_rule: true },
    { ...ITEM, key: "weapon", label: "Weapons", default_folder: "Weapons", aliases: ["weapon", "Weapons"], from_rule: true },
    { ...ITEM, key: "spell", label: "Spells", default_folder: "Spells", aliases: ["spell"], from_rule: true },
  ],
};


const DOCS = [
  { id: "doc_open", name: "First Night", type: "text", body: "A rainy night", properties: [] },
  { id: "ent_vera", name: "Vera", type: "character", body: "Carries a [[Heavy Pistol]]", properties: [{ key: "Reflex", value: "7" }] },
  { id: "ent_gun", name: "Heavy Pistol", type: "weapon", body: "3d6", properties: [{ key: "Range", value: "0-6m DV13" }] },
  { id: "ent_note", name: "Notes", type: "text", body: "Ideas", properties: [] },
];

test("reconcileTree groups rule-defined doc types into folders", () => {
  const tree = reconcileTree([], DOCS, RULE_SCHEMA);
  assert.deepEqual(
    tree.map((n) => [n.kind, n.id, n.parent_id]),
    [
      ["folder", "dir_character", null],
      ["file", "ent_vera", "dir_character"],
      ["folder", "dir_weapon", null],
      ["file", "ent_gun", "dir_weapon"],
      ["file", "doc_open", null],
      ["file", "ent_note", null],
    ],
  );
});

test("reconcileTree preserves custom folders, drops deleted files, and appends newly imported files", () => {
  const saved = [
    { id: "dir_clues", kind: "folder", name: "Clues", parent_id: null },
    { id: "ent_vera", kind: "file", name: "", parent_id: "dir_clues" },
    { id: "ent_gone", kind: "file", name: "", parent_id: "dir_clues" },
  ];
  const tree = reconcileTree(saved, DOCS, RULE_SCHEMA);
  assert(tree.some((n) => n.id === "dir_clues" && n.name === "Clues"));
  assert(!tree.some((n) => n.id === "ent_gone"));
  assert.equal(tree.find((n) => n.id === "ent_vera")?.parent_id, "dir_clues");
  assert(tree.some((n) => n.id === "doc_open"));
  assert(tree.some((n) => n.id === "ent_gun"));
});

test("inferNewDocType matches empty folder name against rule schema", () => {
  const tree = [{ id: "dir_w", kind: "folder", name: "Weapons", parent_id: null }];
  assert.equal(inferNewDocType(tree, new Map(), "dir_w", RULE_SCHEMA), "weapon");

});

test("applyTreeMove moves files into folders and computes ancestors, descendants, and folder paths", () => {
  const base = [
    { id: "dir_a", kind: "folder", name: "Act One", parent_id: null },
    { id: "dir_b", kind: "folder", name: "Clues", parent_id: "dir_a" },
    { id: "doc_1", kind: "file", name: "", parent_id: null },
    { id: "doc_2", kind: "file", name: "", parent_id: "dir_b" },
  ];
  const moved = applyTreeMove(base, "doc_1", { parentId: "dir_b", beforeId: "doc_2" });
  assert.equal(moved.find((n) => n.id === "doc_1")?.parent_id, "dir_b");
  assert.deepEqual(ancestorsOf(moved, "doc_1"), ["dir_b", "dir_a"]);
  assert.equal(folderPathOf(moved, "doc_1"), "Act One / Clues");
  assert.deepEqual(descendantsOf(moved, "dir_a").map((n) => n.id), ["dir_b", "doc_1", "doc_2"]);
});

test("uniqueEntityName avoids collisions with existing names and aliases", () => {
  const entities = [
    { name: "Untitled", aliases: ["Draft"] },
    { name: "Untitled 2", aliases: [] },
  ];
  assert.equal(uniqueEntityName("Untitled", entities), "Untitled 3");
});
