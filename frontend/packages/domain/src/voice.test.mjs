// 守护稿纸配音的前端判定（19-media.md §4.9）：
// 1. 每条记录的下一步操作只由后端状态推导：进行中优先、失败可重试、没配过可配、声线改过可重配、配好的无操作；
// 2. 一幕概况的计数互相一致；
// 3. 连播只放有配音的记录、按稿纸顺序、可从任意一条开始；
// 4. 声线摘要只显示作者可调的参数。
import assert from "node:assert/strict";
import { test } from "node:test";
import { defaultSampleText, playbackQueue, voiceLineAction, voiceSettingsSummary, voiceSummary } from "./voice.ts";

const line = (id, patch = {}) => ({
  event_id: id, act_id: "act_1", speaker_entity_id: null, status: "idle", has_audio: true, asset_id: `med_${id}`,
  duration_ms: 1200, stale: false, characters: 8, error: null, ...patch,
});

test("next action follows backend state", () => {
  assert.equal(voiceLineAction(undefined), null);
  assert.equal(voiceLineAction(line("a", { status: "none", has_audio: false, asset_id: null })), "voice");
  assert.equal(voiceLineAction(line("a", { status: "queued", has_audio: true, stale: true })), "busy");
  assert.equal(voiceLineAction(line("a", { status: "running" })), "busy");
  assert.equal(voiceLineAction(line("a", { status: "failed", has_audio: true })), "retry");
  assert.equal(voiceLineAction(line("a", { stale: true })), "revoice");
  assert.equal(voiceLineAction(line("a")), null);
});

test("act summary counts are consistent", () => {
  const s = voiceSummary([
    line("a"),
    line("b", { stale: true }),
    line("c", { status: "none", has_audio: false }),
    line("d", { status: "queued", has_audio: false }),
    line("e", { status: "failed", has_audio: false }),
  ]);
  assert.deepEqual(s, { total: 5, voiced: 2, missing: 3, stale: 1, active: 1, failed: 1 });
  assert.equal(s.voiced + s.missing, s.total);
});

test("playback queue keeps script order, skips unvoiced lines, and can start anywhere", () => {
  const lines = new Map([["a", line("a")], ["b", line("b", { has_audio: false })], ["c", line("c")], ["d", line("d")]]);
  const order = ["a", "x", "b", "c", "d"];
  assert.deepEqual(playbackQueue(order, lines), ["a", "c", "d"]);
  assert.deepEqual(playbackQueue(order, lines, "b"), ["c", "d"]);
  assert.deepEqual(playbackQueue(order, lines, "c"), ["c", "d"]);
  assert.deepEqual(playbackQueue(order, lines, "missing"), ["a", "c", "d"]);
});

test("settings summary shows only adjustable options", () => {
  assert.equal(voiceSettingsSummary({ voice: "tenor", speed: 1.2, response_format: "mp3", instructions: "" }), "声音 tenor · 语速 1.2");
  assert.equal(voiceSettingsSummary({ instructions: "低沉沙哑，语速偏慢，带一点疲惫和不耐烦" }), "低沉沙哑，语速偏慢，带一点疲惫和…");
  assert.equal(voiceSettingsSummary({}), "");
});

test("default sample lines", () => {
  assert.equal(defaultSampleText(null), "夜色渐深，港口的灯一盏盏亮了起来。");
  assert.equal(defaultSampleText("周衡", "灰港的账房先生"), "我是周衡。灰港的账房先生");
  assert.equal(defaultSampleText("周衡", "很长".repeat(40)).length, 60);
});
