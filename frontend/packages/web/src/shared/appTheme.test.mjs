import assert from "node:assert/strict";
import { test } from "node:test";
import { migrateLegacyTheme, parseThemeChoice } from "./appTheme.ts";

test("parseThemeChoice accepts preset and custom choices and rejects foreign payloads", () => {
  assert.deepEqual(parseThemeChoice('{"kind":"preset","id":"ember"}'), { kind: "preset", id: "ember" });
  assert.deepEqual(parseThemeChoice('{"kind":"custom","hex":"#336699"}'), { kind: "custom", hex: "#336699" });

  assert.equal(parseThemeChoice(null), null);
  assert.equal(parseThemeChoice(""), null);
  assert.equal(parseThemeChoice("{corrupt"), null);
  assert.equal(parseThemeChoice('{"kind":"preset"}'), null);
  assert.equal(parseThemeChoice('{"kind":"custom","hex":42}'), null);
  assert.equal(parseThemeChoice('["preset","ember"]'), null);
});

test("legacy per-module map migrates to its most recently written valid entry", () => {
  const map = {
    "game-1": { kind: "preset", id: "ember" },
    "module-1": { kind: "custom", hex: "#336699" },
  };

  assert.deepEqual(migrateLegacyTheme(JSON.stringify(map)), { kind: "custom", hex: "#336699" });

  const withInvalidTail = {
    "module-1": { kind: "preset", id: "moss" },
    "module-2": { kind: "bogus" },
  };

  assert.deepEqual(migrateLegacyTheme(JSON.stringify(withInvalidTail)), { kind: "preset", id: "moss" });

  assert.equal(migrateLegacyTheme(null), null);
  assert.equal(migrateLegacyTheme("{}"), null);
  assert.equal(migrateLegacyTheme("{corrupt"), null);
  assert.equal(migrateLegacyTheme('["preset"]'), null);
});
