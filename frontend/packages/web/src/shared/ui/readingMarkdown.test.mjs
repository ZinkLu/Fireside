import test from "node:test";
import assert from "node:assert/strict";
import { readingBlocks, readingSpans } from "./readingMarkdown.ts";

test("public reading preserves narrative, headings, quotes, lists and table cells", () => {
  const blocks = readingBlocks("# Adventure\n\nFirst line\nSecond line\n\n> Narration\n> Second sentence\n\n- Characters\n- Locations\n\n| Name | Description |\n| --- | :---: |\n| 林 | Traveler |\n\n```\nOriginal notes\n```");
  assert.deepEqual(blocks.map((block) => block.kind), ["heading", "paragraph", "quote", "list", "table", "code"]);
  assert.equal(blocks[1].text, "First line\nSecond line");
  assert.deepEqual(blocks[4].rows, [["林", "Traveler"]]);
  assert.deepEqual(readingSpans("**Name** and *Dialogue* `Notes`"), [{ kind: "strong", text: "Name" }, { kind: "text", text: " and " }, { kind: "em", text: "Dialogue" }, { kind: "text", text: " " }, { kind: "code", text: "Notes" }]);
  assert.deepEqual(readingSpans("__Bold__ and _Italic_ with under_score"), [{ kind: "strong", text: "Bold" }, { kind: "text", text: " and " }, { kind: "em", text: "Italic" }, { kind: "text", text: " with under_score" }]);
});

test("HTML and unsafe URL syntax remain text, while generated anchor comments are omitted", () => {
  const blocks = readingBlocks('<!-- generated anchor -->\n\n<script>alert(1)</script>\n[Open](javascript:alert(1))');
  assert.equal(blocks.length, 1);
  assert.equal(blocks[0].text, '<script>alert(1)</script>\n[Open](javascript:alert(1))');
  assert.deepEqual(readingSpans('<img src=x onerror=alert(1)>'), [{ kind: "text", text: '<img src=x onerror=alert(1)>' }]);
});

test("a streaming table commits its layout once, when the delimiter line closes", () => {
  const prefix = "Scene cast\n\n";
  const rule = "| Characters | Role |\n| --- | :---: |";

  for (let cut = 1; cut <= rule.length; cut++) {
    assert.deepEqual(readingBlocks(prefix + rule.slice(0, cut), true), [{ kind: "paragraph", text: "Scene cast" }]);
  }

  const row = "\n| Vera | Broker |";

  for (let cut = 1; cut <= row.length; cut++) {
    assert.equal(readingBlocks(prefix + rule + row.slice(0, cut), true)[1].kind, "table");
  }

  assert.equal(readingBlocks(rule)[0].kind, "table");
  assert.deepEqual(readingBlocks("| Plain text"), [{ kind: "paragraph", text: "| Plain text" }]);
  assert.equal(readingBlocks("Read A | B", true)[0].text, "Read A | B");
});
