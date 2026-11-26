import assert from "node:assert/strict";
import { test } from "node:test";
import { classifyRollCritical, computeEndedSummary, formatDuration, formatGameTranscriptMarkdown } from "./endedSummary.ts";

test("formatDuration and classifyRollCritical handle edge cases accurately", () => {
  assert.equal(formatDuration("2026-05-01T10:00:00Z", "2026-05-01T10:00:20Z"), "不到 1 分钟");
  assert.equal(formatDuration("2026-05-01T10:00:00Z", "2026-05-01T10:42:00Z"), "42 分钟");
  assert.equal(formatDuration("2026-05-01T10:00:00Z", "2026-05-01T12:15:00Z"), "2 小时 15 分钟");

  assert.equal(classifyRollCritical({ formula: "1d20+3", dice: [20], success: true }), "crit-success");
  assert.equal(classifyRollCritical({ formula: "2d20kh1+2", dice: [20, 7], success: true }), "crit-success");
  assert.equal(classifyRollCritical({ formula: "1d20+3", dice: [1], success: false }), "crit-fail");
  assert.equal(classifyRollCritical({ formula: "1d20+3", dice: [14], success: true }), null);
});

test("computeEndedSummary and formatGameTranscriptMarkdown derive full recap from existing events", () => {
  const game = {
    title: "春风亭·雪夜刀",
    rules_name: "D&D SRD 5.2.1",
    created_at: "2026-05-01T10:00:00Z",
    updated_at: "2026-05-01T11:25:00Z",
    seats: [
      { id: "gm", name: "GM", role: "gm" },
      { id: "p1", name: "白小楼", role: "player" },
      { id: "p2", name: "柳残阳", role: "player" },
    ],
  };

  const events = [
    {
      id: "e1", game_id: "g1", seq: 1, kind: "scene", text: "春风亭外", created_at: "2026-05-01T10:00:00Z",
      author_seat_id: "gm", visibility: { scope: "public" }, detail: { mechanics: {}, voice: "", shared: [] },
    },
    {
      id: "e2", game_id: "g1", seq: 2, kind: "speech", text: "今夜的雪下得真急。", created_at: "2026-05-01T10:05:00Z",
      author_seat_id: "p1", visibility: { scope: "public" }, detail: { mechanics: {}, voice: "", shared: [] },
    },
    {
      id: "e3", game_id: "g1", seq: 3, kind: "roll", text: "", created_at: "2026-05-01T10:15:00Z",
      author_seat_id: "p1", visibility: { scope: "public" },
      detail: {
        mechanics: {}, voice: "", shared: [],
        roll: { actor: "白小楼", reason: "听雪辨声", formula: "1d20+4", dice: [20], value: 24, target: 15, comparator: ">=", success: true, secret: false },
      },
    },
    {
      id: "e4", game_id: "g1", seq: 4, kind: "roll", text: "", created_at: "2026-05-01T10:25:00Z",
      author_seat_id: "p2", visibility: { scope: "public" },
      detail: {
        mechanics: {}, voice: "", shared: [],
        roll: { actor: "柳残阳", reason: "翻墙潜入", formula: "1d20+2", dice: [1], value: 3, target: 12, comparator: ">=", success: false, secret: false },
      },
    },
    {
      id: "e5", game_id: "g1", seq: 5, kind: "reveal", text: "窗台积雪被袖风扫过。", created_at: "2026-05-01T10:35:00Z",
      author_seat_id: "gm", visibility: { scope: "private" },
      detail: { mechanics: {}, voice: "", shared: [], knowledge_title: "窗台无雪" },
    },
    {
      id: "e6", game_id: "g1", seq: 6, kind: "scene", text: "后院石井", created_at: "2026-05-01T10:50:00Z",
      author_seat_id: "gm", visibility: { scope: "public" }, detail: { mechanics: {}, voice: "", shared: [] },
    },
    {
      id: "e7", game_id: "g1", seq: 7, kind: "speech", text: "刀已归鞘，天也亮了。", created_at: "2026-05-01T11:20:00Z",
      author_seat_id: "p1", visibility: { scope: "public" }, detail: { mechanics: {}, voice: "", shared: [] },
    },
    {
      id: "e8", game_id: "g1", seq: 8, kind: "speech", text: "下回再饮这壶酒。", created_at: "2026-05-01T11:25:00Z",
      author_seat_id: "p2", visibility: { scope: "public" }, detail: { mechanics: {}, voice: "", shared: [] },
    },
  ];

  const summary = computeEndedSummary(game, events, [
    { id: "k1", title: "窗台无雪", text: "窗台积雪被袖风扫过。", source: "revealed" },
    { id: "k2", title: "断剑铭文", text: "刻着旧主人的名讳。", source: "revealed" },
  ]);

  assert.equal(summary.durationLabel, "1 小时 25 分钟");
  assert.equal(summary.sceneCount, 2);
  assert.equal(summary.rollCount, 2);
  assert.equal(summary.critSuccessCount, 1);
  assert.equal(summary.critFailCount, 1);
  assert.deepEqual(summary.clues.map((c) => c.title), ["窗台无雪", "断剑铭文"]);
  assert.deepEqual(summary.lastLines.map((l) => [l.speaker, l.text]), [
    ["白小楼", "刀已归鞘，天也亮了。"],
    ["柳残阳", "下回再饮这壶酒。"],
  ]);

  const md = formatGameTranscriptMarkdown(game, events, summary);
  assert.ok(md.includes("# 春风亭·雪夜刀"));
  assert.ok(md.includes("大成功 1 · 大失败 1"));
  assert.ok(md.includes("断剑铭文"));
  assert.ok(md.includes("刀已归鞘，天也亮了。"));
});
