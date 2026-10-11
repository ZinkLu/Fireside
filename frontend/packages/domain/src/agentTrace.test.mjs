// 守护演出记录视图的消息解析不变式：思考片段提取、时间线分组、形状保守（未知字段忽略、缺字段回退）。
import test from "node:test";
import assert from "node:assert/strict";

import { thinkingSegments, messageTimeline } from "./agentTrace.ts";

const messages = [
  { kind: "request", parts: [{ part_kind: "user-prompt", content: "【档案】\n名字：阿照" }] },
  {
    kind: "response",
    parts: [
      { part_kind: "thinking", content: "先想想他知道什么" },
      { part_kind: "tool-call", tool_name: "recall", args: "港务署" },
    ],
  },
  { kind: "request", parts: [{ part_kind: "tool-return", tool_name: "recall", content: "封港令……" }] },
  { kind: "response", parts: [{ part_kind: "text", content: "我开口了。" }] },
];

test("thinkingSegments extracts thinking parts with message index", () => {
  assert.deepEqual(thinkingSegments(messages), [{ messageIndex: 1, content: "先想想他知道什么" }]);
});

test("thinkingSegments tolerates missing or malformed input", () => {
  assert.deepEqual(thinkingSegments(undefined), []);
  assert.deepEqual(thinkingSegments(null), []);
  assert.deepEqual(thinkingSegments([{}, { parts: "not-an-array" }, { parts: [{ part_kind: "thinking" }] }]), []);
});

test("messageTimeline groups messages into request/response views", () => {
  const timeline = messageTimeline(messages);
  assert.equal(timeline.length, 4);
  assert.deepEqual(
    timeline.map((m) => m.role),
    ["request", "response", "request", "response"],
  );
  assert.deepEqual(timeline[0].parts, [{ kind: "user-prompt", text: "【档案】\n名字：阿照" }]);
  // 工具调用摘要来自工具名与参数
  assert.deepEqual(timeline[1].parts, [
    { kind: "thinking", text: "先想想他知道什么" },
    { kind: "tool-call", text: "recall 港务署" },
  ]);
});

test("messageTimeline returns empty array for missing input", () => {
  assert.deepEqual(messageTimeline(undefined), []);
  assert.deepEqual(messageTimeline([{}]), [{ index: 0, role: "request", parts: [] }]);
});
