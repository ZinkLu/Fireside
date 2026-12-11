import assert from "node:assert/strict";
import { test } from "node:test";
import {
  extractKeyRolls,
  extractSceneChapters,
  rollVerdictOf,
  sceneHeadingOf,
  splitSceneText,
} from "./tableIndex.ts";

const makeEvent = (overrides) => ({
  id: "evt_1",
  game_id: "gam_1",
  seq: 1,
  kind: "narration",
  text: "",
  created_at: "2026-05-01T10:00:00Z",
  author_seat_id: "gm",
  visibility: { kind: "scene", seat_ids: [] },
  detail: { mechanics: {}, voice: "", shared: [] },
  ...overrides,
});

test("splitSceneText separates title and trailing time metadata", () => {
  assert.deepEqual(splitSceneText("Act II · 灯塔, 子时"), { title: "Act II · 灯塔", meta: "子时" });
  assert.deepEqual(splitSceneText("雪夜春风亭"), { title: "雪夜春风亭", meta: "" });
});

test("sceneHeadingOf prefers structured scene fields and retains legacy text fallback", () => {
  // Structured title + time, both containing ", ".
  assert.deepEqual(
    sceneHeadingOf(makeEvent({
      kind: "scene",
      text: "春风亭, 二楼雅间, 子时, 大雪",
      detail: { mechanics: {}, voice: "", shared: [], scene_title: "春风亭, 二楼雅间", scene_time: "子时, 大雪" },
    })),
    { title: "春风亭, 二楼雅间", meta: "子时, 大雪" },
  );

  // Structured title-only with ", " does not mis-split into meta.
  assert.deepEqual(
    sceneHeadingOf(makeEvent({
      kind: "scene",
      text: "春风亭, 二楼雅间",
      detail: { mechanics: {}, voice: "", shared: [], scene_title: "春风亭, 二楼雅间", scene_time: null },
    })),
    { title: "春风亭, 二楼雅间", meta: "" },
  );

  // Structured time-only keeps title empty and puts the full time in meta.
  assert.deepEqual(
    sceneHeadingOf(makeEvent({
      kind: "scene",
      text: "初雪, 子时",
      detail: { mechanics: {}, voice: "", shared: [], scene_title: null, scene_time: "初雪, 子时" },
    })),
    { title: "", meta: "初雪, 子时" },
  );

  // Legacy text-only scene events fall back to splitSceneText.
  assert.deepEqual(
    sceneHeadingOf(makeEvent({ kind: "scene", text: "后院石井, 丑时" })),
    { title: "后院石井", meta: "丑时" },
  );
  assert.deepEqual(
    sceneHeadingOf(makeEvent({ kind: "scene", text: "雪夜春风亭", detail: { mechanics: {}, voice: "", shared: [], scene_title: null, scene_time: null } })),
    { title: "雪夜春风亭", meta: "" },
  );

  // Place-only scene change without title/time yields empty parts.
  assert.deepEqual(
    sceneHeadingOf(makeEvent({ kind: "scene", text: "", detail: { mechanics: {}, voice: "", shared: [], doc: "ent_hall" } })),
    { title: "", meta: "" },
  );
});

test("extractSceneChapters handles comma titles, title-only, time-only, legacy, and place-only events", () => {
  const events = [
    makeEvent({ id: "e1", seq: 1, kind: "scene", text: "初雪, 子时", detail: { mechanics: {}, voice: "", shared: [], scene_time: "初雪, 子时" } }),
    makeEvent({ id: "e2", seq: 2, kind: "scene", text: "", detail: { mechanics: {}, voice: "", shared: [], doc: "ent_hall" } }),
    makeEvent({ id: "e3", seq: 3, kind: "scene", text: "春风亭, 二楼雅间", detail: { mechanics: {}, voice: "", shared: [], scene_title: "春风亭, 二楼雅间" } }),
    makeEvent({ id: "e4", seq: 4, kind: "scene", text: "钟楼, 顶层, 丑时, 风停", detail: { mechanics: {}, voice: "", shared: [], scene_title: "钟楼, 顶层", scene_time: "丑时, 风停" } }),
    makeEvent({ id: "e5", seq: 5, kind: "scene", text: "旧码头, 黎明" }),
  ];

  // fallbackTitle is the latest scene title and must not leak backwards onto an earlier time-only scene.
  const chapters = extractSceneChapters(events, "旧码头");
  assert.deepEqual(chapters.map((c) => [c.index, c.title, c.meta, c.eventId, c.current]), [
    [1, "第 1 幕", "初雪, 子时", "e1", false],
    [2, "春风亭, 二楼雅间", "", "e3", false],
    [3, "钟楼, 顶层", "丑时, 风停", "e4", false],
    [4, "旧码头", "黎明", "e5", true],
  ]);
});

test("extractSceneChapters builds ordered chapter list including implicit opening", () => {
  const events = [
    makeEvent({ id: "e1", seq: 1, kind: "narration", text: "风雪初起。" }),
    makeEvent({ id: "e2", seq: 2, kind: "scene", text: "后院石井, 丑时" }),
    makeEvent({ id: "e3", seq: 3, kind: "speech", text: "谁在那里？" }),
    makeEvent({ id: "e4", seq: 4, kind: "scene", text: "钟楼顶层" }),
  ];

  // fallbackTitle represents the latest game.scene_title, so it must not rename the implicit opening chapter.
  const chapters = extractSceneChapters(events, "钟楼顶层");
  assert.equal(chapters.length, 3);
  assert.deepEqual(chapters.map((c) => [c.index, c.title, c.meta, c.eventId, c.current]), [
    [1, "开场", "", "e1", false],
    [2, "后院石井", "丑时", "e2", false],
    [3, "钟楼顶层", "", "e4", true],
  ]);

  // When no scene transitions exist yet, the single opening chapter uses fallbackTitle.
  const openingOnly = extractSceneChapters([events[0]], "雪夜春风亭");
  assert.deepEqual(openingOnly.map((c) => [c.index, c.title, c.meta, c.eventId, c.current]), [
    [1, "雪夜春风亭", "", "e1", true],
  ]);
});

test("rollVerdictOf classifies success, fail, criticals and neutral checks", () => {
  assert.deepEqual(rollVerdictOf({ formula: "1d20+3", dice: [20], success: true }), { outcome: "crit-success", label: "大成功" });
  assert.deepEqual(rollVerdictOf({ formula: "1d20+3", dice: [1], success: false }), { outcome: "crit-fail", label: "大失败" });
  assert.deepEqual(rollVerdictOf({ formula: "1d20+3", dice: [14], success: true }), { outcome: "success", label: "成功" });
  assert.deepEqual(rollVerdictOf({ formula: "1d20+3", dice: [6], success: false }), { outcome: "fail", label: "失败" });
  assert.deepEqual(rollVerdictOf({ formula: "1d8", dice: [5], success: null }), { outcome: "neutral", label: null });
});

test("extractKeyRolls collects roll summaries with verdicts", () => {
  const seats = [{ id: "p1", name: "方小满" }];

  const events = [
    makeEvent({
      id: "r1",
      seq: 5,
      kind: "roll",
      author_seat_id: "p1",
      detail: {
        mechanics: {}, voice: "", shared: [],
        roll: { actor: "", reason: "破开门闩", formula: "1d20+2", dice: [16], value: 18, target: 13, comparator: ">=", success: true, secret: false },
      },
    }),
  ];

  const rolls = extractKeyRolls(events, seats);
  assert.equal(rolls.length, 1);
  assert.deepEqual(rolls[0], {
    id: "r1",
    eventId: "r1",
    seq: 5,
    actor: "方小满",
    reason: "破开门闩",
    formula: "1d20+2",
    value: 18,
    outcome: "success",
    verdictLabel: "成功",
    secret: false,
  });
});
