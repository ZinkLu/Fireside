// Trace parser tests cover thinking parts, grouped messages, missing fields, and unknown shapes.
import test from "node:test";
import assert from "node:assert/strict";

import { thinkingSegments, messageTimeline } from "./agentTrace.ts";

const messages = [
  { kind: "request", parts: [{ part_kind: "user-prompt", content: "[Profile]\nName: Quinn" }] },
  {
    kind: "response",
    parts: [
      { part_kind: "thinking", content: "Recall what the witness knows." },
      { part_kind: "tool-call", tool_name: "recall", args: "Harbor office" },
    ],
  },
  { kind: "request", parts: [{ part_kind: "tool-return", tool_name: "recall", content: "The harbor is closed." }] },
  { kind: "response", parts: [{ part_kind: "text", content: "I speak up." }] },
];

test("thinkingSegments extracts thinking parts with message index", () => {
  assert.deepEqual(thinkingSegments(messages), [{ messageIndex: 1, content: "Recall what the witness knows." }]);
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
  assert.deepEqual(timeline[0].parts, [{ kind: "user-prompt", text: "[Profile]\nName: Quinn" }]);
  // Tool call summaries include the tool name and arguments.
  assert.deepEqual(timeline[1].parts, [
    { kind: "thinking", text: "Recall what the witness knows." },
    { kind: "tool-call", text: "recall Harbor office" },
  ]);
});

test("messageTimeline reads a prompt sent in pieces as its text, without the cache point between them", () => {
  // An AI seat's turn prompt, then its notebook behind a cache point, as the trace stores the request it sent.
  const content = [
    '{"events":[]}',
    { kind: "cache-point", ttl: "5m" },
    { content: "Typed text.", metadata: null, kind: "text-content" },
    '{"my_note":"Pay the ferryman."}',
  ];

  const timeline = messageTimeline([{ kind: "request", parts: [{ part_kind: "user-prompt", content }] }]);

  assert.deepEqual(timeline[0].parts, [
    { kind: "user-prompt", text: '{"events":[]}\n\nTyped text.\n\n{"my_note":"Pay the ferryman."}' },
  ]);
});

test("messageTimeline returns empty array for missing input", () => {
  assert.deepEqual(messageTimeline(undefined), []);
  assert.deepEqual(messageTimeline([{}]), [{ index: 0, role: "request", parts: [] }]);
});
