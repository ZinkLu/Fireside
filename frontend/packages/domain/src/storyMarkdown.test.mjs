import assert from "node:assert/strict";
import { test } from "node:test";
import {
  countBlockChars,
  countInlineChars,
  parseStoryBlocks,
  parseStoryInline,
  sliceInlineNodes,
  sliceStoryBlocks,
} from "./storyMarkdown.ts";

test("parseStoryInline handles bold, italic, bold-italic, strikethrough, inline code, and escapes", () => {
  const nodes = parseStoryInline("他低声说：**别碰**那盏*琉璃灯*，***小心***~~旧印~~与`暗格`\\*。");
  assert.deepEqual(nodes, [
    { kind: "text", text: "他低声说：" },
    { kind: "strong", text: "别碰" },
    { kind: "text", text: "那盏" },
    { kind: "em", text: "琉璃灯" },
    { kind: "text", text: "，" },
    { kind: "strong-em", text: "小心" },
    { kind: "del", text: "旧印" },
    { kind: "text", text: "与" },
    { kind: "code", text: "暗格" },
    { kind: "text", text: "*。" },
  ]);
});

test("parseStoryInline preserves snake_case identifiers and raw HTML as plain text", () => {
  const nodes = parseStoryInline("foo_bar_baz <script>alert(1)</script> _斜体_ __加粗__");
  assert.deepEqual(nodes, [
    { kind: "text", text: "foo_bar_baz <script>alert(1)</script> " },
    { kind: "em", text: "斜体" },
    { kind: "text", text: " " },
    { kind: "strong", text: "加粗" },
  ]);
});

test("parseStoryInline avoids marker flicker on unclosed trailing syntax while streaming", () => {
  assert.deepEqual(parseStoryInline("他看着**", true), [{ kind: "text", text: "他看着" }]);
  assert.deepEqual(parseStoryInline("他看着**门环", true), [
    { kind: "text", text: "他看着" },
    { kind: "strong", text: "门环" },
  ]);
  assert.deepEqual(parseStoryInline("轻声*低语", true), [
    { kind: "text", text: "轻声" },
    { kind: "em", text: "低语" },
  ]);
  assert.deepEqual(parseStoryInline("触发`检", true), [
    { kind: "text", text: "触发" },
    { kind: "code", text: "检" },
  ]);
});

test("parseStoryBlocks separates paragraphs, quotes, lists, and headings", () => {
  const blocks = parseStoryBlocks(
    "第一段**加粗**。\n\n> 墙角留着*旧字*。\n\n- 线索一\n- **线索二**\n\n### 尾声",
  );

  assert.equal(blocks.length, 4);
  assert.equal(blocks[0].kind, "paragraph");
  assert.equal(blocks[1].kind, "quote");
  assert.equal(blocks[2].kind, "list");
  assert.equal(blocks[3].kind, "heading");
  assert.equal(countInlineChars(blocks[0].inlines), 6);
  assert.equal(countBlockChars(blocks), 6 + 7 + 3 + 3 + 2);
});

test("sliceInlineNodes and sliceStoryBlocks cut cleanly on visible character count without flashing syntax", () => {
  const nodes = parseStoryInline("看**门环**。");
  assert.equal(countInlineChars(nodes), 4);
  assert.deepEqual(sliceInlineNodes(nodes, 2), [
    { kind: "text", text: "看" },
    { kind: "strong", text: "门" },
  ]);

  const blocks = parseStoryBlocks("第一段\n\n第二**段**");
  const sliced = sliceStoryBlocks(blocks, 5);
  assert.equal(sliced.length, 2);
  assert.deepEqual(sliced[1], {
    kind: "paragraph",
    inlines: [{ kind: "text", text: "第二" }],
  });
});

test("parseStoryBlocks handles thematic horizontal rules without counting extra characters", () => {
  const blocks = parseStoryBlocks("前一段。\n\n---\n\n后一段。");
  assert.equal(blocks.length, 3);
  assert.deepEqual(blocks[1], { kind: "hr" });
  assert.equal(countBlockChars(blocks), 8);

  const sliced = sliceStoryBlocks(blocks, 5);
  assert.equal(sliced.length, 3);
  assert.deepEqual(sliced[1], { kind: "hr" });
  assert.deepEqual(sliced[2], { kind: "paragraph", inlines: [{ kind: "text", text: "后" }] });
});
