import assert from "node:assert/strict";
import { test } from "node:test";
import { splitHighlight } from "./quickOpenHighlight.ts";

test("splitHighlight highlights single and multi-token queries case-insensitively", () => {
  assert.deepEqual(splitHighlight("古铜雾钟", "雾钟"), [
    { text: "古铜", hit: false },
    { text: "雾钟", hit: true },
  ]);

  assert.deepEqual(splitHighlight("Aboleth Lair", "aboleth lair"), [
    { text: "Aboleth", hit: true },
    { text: " ", hit: false },
    { text: "Lair", hit: true },
  ]);

  assert.deepEqual(splitHighlight("春风亭", ""), [{ text: "春风亭", hit: false }]);
});
