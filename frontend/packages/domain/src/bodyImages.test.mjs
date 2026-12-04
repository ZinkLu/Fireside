import test from "node:test";
import assert from "node:assert/strict";
import {
  extractBodyImages,
  formatBodyImageBlock,
  hasStandaloneBodyImage,
  parseBodyImageBlock,
} from "./bodyImages.ts";

test("parseBodyImageBlock recognizes standalone asset images and rejects inline or external forms", () => {
  assert.deepEqual(parseBodyImageBlock("![雪夜酒馆](asset:med_01ABC)"), { alt: "雪夜酒馆", assetId: "med_01ABC" });
  assert.deepEqual(parseBodyImageBlock("![](asset:med_1)"), { alt: "", assetId: "med_1" });
  assert.deepEqual(parseBodyImageBlock("   ![Dusk](asset:med_dusk_2)  "), { alt: "Dusk", assetId: "med_dusk_2" });

  for (const raw of [
    "Text ![Snow](asset:med_1)",
    "![Snow](asset:med_1) more",
    "![External](https://example.com/a.png)",
    "![Relative](./img.png)",
    "![BadId](asset:ent_1)",
    "    ![IndentedCode](asset:med_1)",
    "![One](asset:med_1)\n![Two](asset:med_2)",
    "> ![Quote](asset:med_1)",
  ]) {
    assert.equal(parseBodyImageBlock(raw), null, raw);
  }
});

test("formatBodyImageBlock sanitizes newlines and closing brackets for lossless round-trip", () => {
  const formatted = formatBodyImageBlock("第一行\n第二行[注]", "med_42");
  assert.equal(formatted, "![第一行 第二行[注](asset:med_42)");
  assert.deepEqual(parseBodyImageBlock(formatted), { alt: "第一行 第二行[注", assetId: "med_42" });
});

test("extractBodyImages skips inline images, adjacent text lines, setext headings, and code fences", () => {
  const md = [
    "# 酒馆",
    "![标题后](asset:med_h1)",
    "",
    "正文中的 ![行内](asset:med_inline) 和 [[林]]。",
    "",
    "![雪夜酒馆](asset:med_snow)",
    "",
    "紧邻上行",
    "![不算独立](asset:med_adj1)",
    "",
    "![紧邻下划线](asset:med_setext)",
    "---",
    "",
    "```md",
    "![代码块内](asset:med_code)",
    "```",
    "![代码块后](asset:med_after_code)",
    "",
    "![外链](https://example.com/x.png)",
    "",
    "![冲突后](asset:med_brawl)",
    "> 紧接引用",
  ].join("\n");

  assert.deepEqual(extractBodyImages(md), [
    { alt: "标题后", assetId: "med_h1" },
    { alt: "雪夜酒馆", assetId: "med_snow" },
    { alt: "代码块后", assetId: "med_after_code" },
    { alt: "冲突后", assetId: "med_brawl" },
  ]);
  assert.equal(hasStandaloneBodyImage(md), true);
  assert.equal(hasStandaloneBodyImage("仅文字 ![行内](asset:med_1)"), false);
});
