import assert from "node:assert/strict";
import { test } from "node:test";
import { parseThemeChoice } from "./appTheme.ts";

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
