import assert from "node:assert/strict";
import { test } from "node:test";
import {
  alignParagraphs,
  buildThreeWayDiff,
  buildTwoWayDiff,
  circledNumber,
  diffInlineTokens,
  projectAfterSpans,
  projectBeforeSpans,
  splitDiffParagraphs,
} from "./textDiff.ts";

function joinBefore(spans) {
  return projectBeforeSpans(spans).map((s) => s.text).join("");
}

function joinAfter(spans) {
  return projectAfterSpans(spans).map((s) => s.text).join("");
}

test("circledNumber returns vermilion annotation numerals ①..⑳ and parenthesized fallback", () => {
  assert.equal(circledNumber(0), "①");
  assert.equal(circledNumber(1), "②");
  assert.equal(circledNumber(2), "③");
  assert.equal(circledNumber(19), "⑳");
  assert.equal(circledNumber(20), "(21)");
});

test("splitDiffParagraphs preserves fenced code blocks containing blank lines", () => {
  const md = "First para.\n\n```python\ndef roll():\n\n    return 20\n```\n\nLast para.";
  assert.deepEqual(splitDiffParagraphs(md, "prose"), [
    "First para.",
    "```python\ndef roll():\n\n    return 20\n```",
    "Last para.",
  ]);
  assert.deepEqual(splitDiffParagraphs("a\nb\nc", "lines"), ["a", "b", "c"]);
});

test("diffInlineTokens highlights changed English and CJK words losslessly", () => {
  const pairs = [
    ["Old bronze bell rings at dusk.", "Silver enchanted bell rings at dusk."],
    ["老旧的青铜钟在黄昏敲响。", "银亮的附魔钟在黄昏敲响。"],
    ["First paragraph about harbor maps.", "First paragraph about celestial maps."],
    ["Keep prefix, delete middle, keep suffix.", "Keep prefix, keep suffix."],
    ["", "Newly added text"],
    ["Removed text", ""],
  ];

  for (const [before, after] of pairs) {
    const spans = diffInlineTokens(before, after);
    assert.equal(joinBefore(spans), before);
    assert.equal(joinAfter(spans), after);
  }

  const enSpans = diffInlineTokens("Old bronze bell rings at dusk.", "Silver enchanted bell rings at dusk.");
  assert.deepEqual(enSpans, [
    { kind: "removed", text: "Old bronze" },
    { kind: "added", text: "Silver enchanted" },
    { kind: "equal", text: " bell rings at dusk." },
  ]);

  const zhSpans = diffInlineTokens("老旧的青铜钟在黄昏敲响。", "银亮的附魔钟在黄昏敲响。");
  assert.ok(zhSpans.some((s) => s.kind === "removed" && s.text === "老旧"));
  assert.ok(zhSpans.some((s) => s.kind === "added" && s.text === "银亮"));
  assert.ok(zhSpans.some((s) => s.kind === "equal" && s.text === "的"));
  assert.ok(zhSpans.some((s) => s.kind === "equal" && s.text === "钟在黄昏敲响。"));
});

test("alignParagraphs pairs edited paragraphs and anchors unchanged ones across insertions", () => {
  const oldParas = [
    "雾港码头的雾灯每晚准时亮起。",
    "老旧的青铜钟悬挂在礼拜堂高塔顶端，在黄昏敲响。",
    "渡船最后一次靠岸在子夜前。",
  ];

  const newParas = [
    "雾港码头的雾灯每晚准时亮起。",
    "新增的港口巡逻记录。",
    "银亮的附魔钟悬挂在礼拜堂高塔顶端，在黄昏敲响。",
    "渡船最后一次靠岸在子夜前。",
  ];

  assert.deepEqual(alignParagraphs(oldParas, newParas), [
    [0, 0],
    [1, 2],
    [2, 3],
  ]);
});

test("alignParagraphs handles large documents via Hunt-Szymanski LCS and banded DP", () => {
  const oldParas = Array.from({ length: 80 }, (_, i) => `第 ${String(i + 1)} 段雾港编年史记录，详述潮汐与钟声的规律。`);
  const newParas = [...oldParas];
  newParas[35] = "第 36 段雾港编年史记录，详述潮汐与银钟回响的规律。";
  newParas.splice(10, 0, "额外插入的一段新传闻。");
  const pairs = alignParagraphs(oldParas, newParas);
  assert.equal(pairs.length, 80);
  assert.deepEqual(pairs[0], [0, 0]);
  assert.deepEqual(pairs[35], [35, 36]);
  assert.deepEqual(pairs[79], [79, 80]);
});

test("buildTwoWayDiff collapses consecutive unchanged paragraphs and exposes word diff on modified ones", () => {
  const before = "Para one stays.\n\nPara two stays.\n\nOld bronze bell rings.\n\nPara four stays.";
  const after = "Para one stays.\n\nPara two stays.\n\nSilver bronze bell rings.\n\nPara four stays.";
  const items = buildTwoWayDiff(before, after, "prose");

  assert.equal(items.length, 3);
  assert.deepEqual(items[0], { kind: "collapsed", paragraphs: ["Para one stays.", "Para two stays."] });
  assert.equal(items[1].kind, "modified");

  if (items[1].kind === "modified") {
    assert.deepEqual(items[1].spans, [
      { kind: "removed", text: "Old" },
      { kind: "added", text: "Silver" },
      { kind: "equal", text: " bronze bell rings." },
    ]);
  }

  assert.deepEqual(items[2], { kind: "collapsed", paragraphs: ["Para four stays."] });
});

test("buildThreeWayDiff aligns base, proposal, and current paragraphs, folding unchanged ones and highlighting conflicts", () => {
  const base = "Unchanged opening.\n\nOld bronze bell rings at dusk.\n\nUnchanged closing A.\n\nUnchanged closing B.";
  const ours = "Unchanged opening.\n\nSilver enchanted bell rings at dusk.\n\nUnchanged closing A.\n\nUnchanged closing B.";
  const theirs = "Unchanged opening.\n\nCracked iron bell rings at dusk.\n\nUnchanged closing A.\n\nUnchanged closing B.";

  const items = buildThreeWayDiff(base, ours, theirs, "prose");
  assert.equal(items.length, 3);
  assert.deepEqual(items[0], { kind: "collapsed", paragraphs: ["Unchanged opening."] });
  assert.equal(items[1].kind, "row");

  if (items[1].kind === "row") {
    assert.equal(items[1].status, "conflict");
    assert.equal(items[1].baseSpans.map((s) => s.text).join(""), "Old bronze bell rings at dusk.");
    assert.equal(items[1].oursSpans.map((s) => s.text).join(""), "Silver enchanted bell rings at dusk.");
    assert.equal(items[1].theirsSpans.map((s) => s.text).join(""), "Cracked iron bell rings at dusk.");
    assert.ok(items[1].baseSpans.some((s) => s.kind === "removed" && s.text.includes("Old bronze")));
    assert.ok(items[1].oursSpans.some((s) => s.kind === "added" && s.text.includes("Silver enchanted")));
    assert.ok(items[1].theirsSpans.some((s) => s.kind === "added" && s.text.includes("Cracked iron")));
  }

  assert.deepEqual(items[2], { kind: "collapsed", paragraphs: ["Unchanged closing A.", "Unchanged closing B."] });
});

test("buildThreeWayDiff handles missing baseline by comparing proposal and current directly", () => {
  const items = buildThreeWayDiff("", "Silver bell rings.", "Iron bell rings.", "prose");
  assert.equal(items.length, 1);
  assert.equal(items[0].kind, "row");

  if (items[0].kind === "row") {
    assert.equal(items[0].status, "conflict");
    assert.equal(items[0].base, null);
    assert.equal(items[0].oursSpans.map((s) => s.text).join(""), "Silver bell rings.");
    assert.equal(items[0].theirsSpans.map((s) => s.text).join(""), "Iron bell rings.");
    assert.ok(items[0].oursSpans.some((s) => s.kind === "added" && s.text === "Silver"));
    assert.ok(items[0].theirsSpans.some((s) => s.kind === "added" && s.text === "Iron"));
  }
});
