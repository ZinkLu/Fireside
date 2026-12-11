import assert from "node:assert/strict";
import { test } from "node:test";
import { formatDuration, mapRecapToEndedSummary, transcriptDownloadFilename } from "./endedSummary.ts";

test("formatDuration handles edge cases accurately", () => {
  assert.equal(formatDuration("2026-05-01T10:00:00Z", "2026-05-01T10:00:20Z"), "不到 1 分钟");
  assert.equal(formatDuration("2026-05-01T10:00:00Z", "2026-05-01T10:42:00Z"), "42 分钟");
  assert.equal(formatDuration("2026-05-01T10:00:00Z", "2026-05-01T12:00:00Z"), "2 小时");
  assert.equal(formatDuration("2026-05-01T10:00:00Z", "2026-05-01T12:15:00Z"), "2 小时 15 分钟");
  assert.equal(formatDuration(null, "2026-05-01T12:15:00Z"), "片刻");
});

test("mapRecapToEndedSummary projects backend recap stats, clues, and final lines", () => {
  const summary = mapRecapToEndedSummary({
    started_at: "2026-05-01T10:00:00Z",
    ended_at: "2026-05-01T11:25:00Z",
    duration_seconds: 5100,
    scene_count: 4,
    roll_count: 12,
    crit_success_count: 2,
    crit_fail_count: 1,
    clues: [
      { key: "evt_1", title: "窗台无雪", text: "窗台积雪被袖风扫过。" },
      { key: "knw_2", title: "", text: "刻着旧主人的名讳。" },
    ],
    last_lines: [
      { key: "sea_1", speaker: "白小楼", text: "刀已归鞘，天也亮了。", seat_id: "sea_1" },
      { key: "voice:店小二", speaker: "店小二", text: "下回再饮这壶酒。", seat_id: null },
      { key: "speaker:unknown", speaker: "", text: "远处钟声未绝。", seat_id: null },
    ],
  });

  assert.equal(summary.durationLabel, "1 小时 25 分钟");
  assert.equal(summary.sceneCount, 4);
  assert.equal(summary.rollCount, 12);
  assert.equal(summary.critSuccessCount, 2);
  assert.equal(summary.critFailCount, 1);
  assert.deepEqual(summary.clues, [
    { key: "evt_1", title: "窗台无雪", text: "窗台积雪被袖风扫过。" },
    { key: "knw_2", title: "一条线索", text: "刻着旧主人的名讳。" },
  ]);
  assert.deepEqual(summary.lastLines, [
    { key: "sea_1", speaker: "白小楼", text: "刀已归鞘，天也亮了。", seatId: "sea_1" },
    { key: "voice:店小二", speaker: "店小二", text: "下回再饮这壶酒。", seatId: null },
    { key: "speaker:unknown", speaker: "有人", text: "远处钟声未绝。", seatId: null },
  ]);
  assert.equal(transcriptDownloadFilename("春风亭/雪夜\\刀"), "春风亭-雪夜-刀-回放记录.md");
});
