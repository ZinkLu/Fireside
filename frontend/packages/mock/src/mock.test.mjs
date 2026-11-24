import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { MODULE_THEME_PRESETS } from "@fireside/theme";
import { MOCK_ACTIVE_GAMES, MOCK_MODULES, MOCK_NEXT_BEATS, MOCK_TABLE_FEEDS } from "./data.ts";

test("the design workbench previews bundled document-tree modules", () => {
  const validThemes = new Set(MODULE_THEME_PRESETS.map(preset => preset.id));
  for (const mod of MOCK_MODULES) {
    const manifest = new URL(`../../../../backend/libs/fireside-samples/src/fireside_samples/play/${mod.id}/module.md`, import.meta.url);
    const source = readFileSync(manifest, "utf8");
    assert.ok(source.includes(`title: ${mod.title}\n`));
    assert.ok(source.includes("rules: dnd5e_srd"));
    assert.ok(validThemes.has(mod.themeId));
    assert.ok(MOCK_TABLE_FEEDS[mod.id]?.length && MOCK_NEXT_BEATS[mod.id]?.length);
    const docs = new Map(mod.fileTree.map(doc => [doc.id, doc]));
    assert.equal(docs.size, mod.fileTree.length);
    for (const doc of docs.values()) {
      if (doc.parent_id !== null) assert.equal(docs.get(doc.parent_id)?.kind, "folder");
      if (doc.kind === "file") assert.ok(mod.docTypes.some(type => type.value === doc.doc_type));
    }
    assert.ok(mod.cast.length);
    for (const person of mod.cast) {
      const doc = docs.get(person.id);
      assert.equal(doc.doc_type, "character");
      assert.equal(person.summary, doc.summary);
    }
  }
});

test("each game resumes with its own module and seat", () => {
  for (const game of MOCK_ACTIVE_GAMES) {
    const mod = MOCK_MODULES.find(item => item.id === game.moduleId);
    assert.ok(mod?.cast.some(person => person.name === game.mySeatName && person.seatIndex === game.mySeatIndex));
  }
});
