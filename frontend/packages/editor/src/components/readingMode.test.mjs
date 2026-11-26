import assert from "node:assert/strict";
import { test } from "node:test";
import { detectProseMeasure, isDuplicateLeadingH1, normalizeHeadingTitle } from "./readingMode.ts";

test("normalizeHeadingTitle and isDuplicateLeadingH1 detect matching document titles", () => {
  assert.equal(normalizeHeadingTitle("#   Fireball  "), "fireball");
  assert.equal(isDuplicateLeadingH1("Aboleth", "Aboleth"), true);
  assert.equal(isDuplicateLeadingH1("  aboleth ", "Aboleth"), true);
  assert.equal(isDuplicateLeadingH1("沉钟礼拜堂", "沉钟礼拜堂"), true);
  assert.equal(isDuplicateLeadingH1("港口", "灰港"), false);
  assert.equal(isDuplicateLeadingH1("Aboleth", undefined), false);
});

test("detectProseMeasure distinguishes CJK prose (38em) from English prose (68ch)", () => {
  assert.equal(detectProseMeasure("春风亭外大雪纷飞，炭火在铜盆里轻轻作响，刀鞘上的霜花渐渐化开。"), "cjk");
  assert.equal(detectProseMeasure("A bright streak flashes from your pointing finger to a point you choose within range and then blossoms with a low roar."), "latin");
  assert.equal(detectProseMeasure("D&D 5e 中的火球术（Fireball）会在二十尺半径球形区域内炸开烈焰。"), "cjk");
  assert.equal(detectProseMeasure(""), "cjk");
});
