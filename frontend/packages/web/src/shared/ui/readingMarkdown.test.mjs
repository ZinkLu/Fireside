import test from "node:test";
import assert from "node:assert/strict";
import { readingBlocks, readingSpans } from "./readingMarkdown.ts";

test("public reading preserves narrative, headings, quotes, lists and table cells", () => {
  const blocks = readingBlocks("# 剧本\n\n第一行\n第二行\n\n> 旁白\n> 第二句\n\n- 人物\n- 地点\n\n| 名称 | 内容 |\n| --- | :---: |\n| 林 | 旅人 |\n\n```\n原始记录\n```");
  assert.deepEqual(blocks.map((block) => block.kind), ["heading", "paragraph", "quote", "list", "table", "code"]);
  assert.equal(blocks[1].text, "第一行\n第二行");
  assert.deepEqual(blocks[4].rows, [["林", "旅人"]]);
  assert.deepEqual(readingSpans("**名字** 与 *对白* `记录`"), [{ kind: "strong", text: "名字" }, { kind: "text", text: " 与 " }, { kind: "em", text: "对白" }, { kind: "text", text: " " }, { kind: "code", text: "记录" }]);
});

test("HTML and unsafe URL syntax remain text, while generated anchor comments are omitted", () => {
  const blocks = readingBlocks('<!-- generated anchor -->\n\n<script>alert(1)</script>\n[打开](javascript:alert(1))');
  assert.equal(blocks.length, 1);
  assert.equal(blocks[0].text, '<script>alert(1)</script>\n[打开](javascript:alert(1))');
  assert.deepEqual(readingSpans('<img src=x onerror=alert(1)>'), [{ kind: "text", text: '<img src=x onerror=alert(1)>' }]);
});
