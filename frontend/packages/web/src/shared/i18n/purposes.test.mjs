import assert from "node:assert/strict";
import test from "node:test";
import { purposeLabel } from "./purposes.ts";

test("Table purposes that share the GM role read differently", () => {
  const labels = ["gm_turn", "gm_voice", "gm_prep", "channel_judge", "seat_turn", "compact"].map(purposeLabel);

  assert.deepEqual(labels, ["GM 回应", "GM 代 NPC 发言", "幕后准备", "发言队列判断", "AI 座位发言", "上下文压缩"]);
  assert.equal(new Set(labels).size, labels.length);
});

test("Every purpose the server sends has its own name", () => {
  const server = ["authoring_chat", "authoring_generate", "rule_sandbox", "wiki_rewrite", "summary_draft", "gm_turn", "gm_voice", "gm_prep", "seat_turn", "channel_judge", "compact"];

  assert.deepEqual(server.filter((purpose) => purposeLabel(purpose) === "其他调用"), []);
});

test("An unknown purpose reads as another call instead of its identifier", () => {
  assert.equal(purposeLabel("future_purpose"), "其他调用");
  assert.equal(purposeLabel(""), "其他调用");
});
