import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";

registerHooks({ resolve(specifier, context, nextResolve) {
  if (specifier.startsWith("./") && !/\.[a-z]+$/.test(specifier)) return nextResolve(`${specifier}.ts`, context);
  return nextResolve(specifier, context);
} });
const { readAuthoringSessionAfterDisconnect, streamAuthoringMessage } = await import("./authoring.ts");
const { createClient } = await import("./client.ts");

const encoder = new TextEncoder();
const input = { content: "检查人物关系", mode: "ask", web_search: false };
const result = {
  session: { id: "session-1", world_id: "world-1", title: "检查人物关系", loop: "codex", created_at: "2026-10-14T00:00:00Z", updated_at: "2026-10-14T00:01:00Z" },
  message: { id: "message-2", session_id: "session-1", role: "assistant", content: "人物关系清晰。", citations: [], created_at: "2026-10-14T00:01:00Z" },
  proposal: null,
};
const frame = (event, data) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
const streamResponse = (wire) => new Response(wire, { headers: { "content-type": "text/event-stream; charset=utf-8" } });

test("POST streams cumulative answer snapshots before completion, preserving auth, seat and UTF-8 boundaries", async () => {
  let stream;
  let cancelled = false;
  let fetchCount = 0;
  const received = [];
  const firstAnswer = Promise.withResolvers();
  const client = createClient({ baseUrl: "https://fireside.example/api/v1", token: "local-test-token", asSeat: "seat-1", fetch: async (url, init) => {
    fetchCount += 1;
    assert.equal(url, "https://fireside.example/api/v1/authoring/sessions/session%20%2F1/messages/stream?as_seat=seat-1");
    assert.equal(init.method, "POST");
    assert.equal(init.headers.Authorization, "Bearer local-test-token");
    assert.equal(init.headers.Accept, "text/event-stream");
    assert.deepEqual(JSON.parse(init.body), input);
    return new Response(new ReadableStream({ start(controller) { stream = controller; }, cancel() { cancelled = true; } }), { headers: { "content-type": "text/event-stream" } });
  } });
  let completed = false;
  const pending = streamAuthoringMessage(client, "session /1", input, (event) => {
    received.push(event);
    if (event.type === "answer") firstAnswer.resolve();
  }).then((value) => { completed = true; return value; });
  for (const byte of encoder.encode(`: heartbeat\n\n${frame("status", { message: "正在读取资料…" })}${frame("answer", { content: "人物" })}`)) stream.enqueue(Uint8Array.of(byte));
  await firstAnswer.promise;
  assert.equal(completed, false);
  assert.deepEqual(received, [{ type: "status", message: "正在读取资料…" }, { type: "answer", content: "人物" }]);
  stream.enqueue(encoder.encode(frame("answer", { content: "人物关系清晰。" }) + frame("complete", result)));
  assert.deepEqual(await pending, result);
  assert.deepEqual(received.at(-1), { type: "answer", content: "人物关系清晰。" });
  assert.equal(fetchCount, 1);
  assert.equal(cancelled, true);
});

test("a server stream error keeps already delivered text and rejects without retrying", async () => {
  let calls = 0;
  const received = [];
  const client = createClient({ fetch: async () => {
    calls += 1;
    return streamResponse(frame("answer", { content: "已经收到的部分正文" }) + frame("error", { code: "E_PROVIDER_UNAVAILABLE", detail: "模型连接中断" }));
  } });
  await assert.rejects(streamAuthoringMessage(client, "session-1", input, (event) => { received.push(event); }), { code: "E_PROVIDER_UNAVAILABLE", detail: "模型连接中断" });
  assert.deepEqual(received, [{ type: "answer", content: "已经收到的部分正文" }]);
  assert.equal(calls, 1);
});

test("an incomplete response rejects instead of reporting a saved reply or replaying the POST", async () => {
  let calls = 0;
  const client = createClient({ fetch: async () => { calls += 1; return streamResponse(frame("answer", { content: "部分正文" })); } });
  await assert.rejects(streamAuthoringMessage(client, "session-1", input, () => undefined), { code: "C_NETWORK" });
  assert.equal(calls, 1);
});

test("HTTP errors and malformed stream frames retain the normal API error semantics", async () => {
  const cases = [
    [new Response(JSON.stringify({ code: "E_AUTH_REQUIRED" }), { status: 401, headers: { "content-type": "application/problem+json" } }), "E_AUTH_REQUIRED"],
    [new Response("<html>wrong proxy</html>", { headers: { "content-type": "text/html" } }), "C_PARSE"],
    [streamResponse("event: answer\ndata: broken\n\n"), "C_PARSE"],
    [streamResponse(frame("answer", { content: 123 })), "C_PARSE"],
    [streamResponse(frame("complete", {})), "C_PARSE"],
  ];
  for (const [response, code] of cases) {
    const client = createClient({ fetch: async () => response });
    await assert.rejects(streamAuthoringMessage(client, "session-1", input, () => undefined), { code });
  }
});

test("idle timeout aborts the actual request and never reconnects", async () => {
  let calls = 0;
  let aborted = false;
  const client = createClient({ timeoutMs: 20, fetch: async (_, init) => {
    calls += 1;
    return new Response(new ReadableStream({ start(controller) {
      init.signal.addEventListener("abort", () => { aborted = true; controller.error(new DOMException("Aborted", "AbortError")); }, { once: true });
    } }), { headers: { "content-type": "text/event-stream" } });
  } });
  await assert.rejects(streamAuthoringMessage(client, "session-1", input, () => undefined), { code: "C_TIMEOUT" });
  assert.equal(aborted, true);
  assert.equal(calls, 1);
});

test("caller abort reaches the transport even when already aborted before submission", async () => {
  const controller = new AbortController();
  controller.abort();
  const client = createClient({ fetch: async (_, init) => {
    assert.equal(init.signal.aborted, true);
    throw new DOMException("Aborted", "AbortError");
  } });
  await assert.rejects(streamAuthoringMessage(client, "session-1", input, () => undefined, { signal: controller.signal }), { name: "AbortError" });
});

test("disconnect recovery stops after five seconds even if HTTP headers arrived but the JSON body stalls", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let aborted = false;
  const client = createClient({ timeoutMs: 180_000, fetch: async (_, init) => new Response(new ReadableStream({ start(controller) {
    init.signal.addEventListener("abort", () => { aborted = true; controller.error(new DOMException("Aborted", "AbortError")); }, { once: true });
  } }), { headers: { "content-type": "application/json" } }) });
  const read = readAuthoringSessionAfterDisconnect(client, "session-1");
  await Promise.resolve();
  t.mock.timers.tick(5000);
  assert.equal(await read, undefined);
  assert.equal(aborted, true);
});

test("disconnect recovery reads a saved turn with the original identity and does not retry a failed read", async () => {
  const detail = { session: result.session, messages: [result.message], proposals: [] };
  let calls = 0;
  const client = createClient({ token: "test-token", asSeat: "seat-1", fetch: async (url, init) => {
    calls += 1;
    assert.equal(url, "/api/v1/authoring/sessions/session%20%2F1?as_seat=seat-1");
    assert.equal(init.headers.Authorization, "Bearer test-token");
    return Response.json(detail);
  } });
  assert.deepEqual(await readAuthoringSessionAfterDisconnect(client, "session /1"), detail);
  assert.equal(calls, 1);
  const failed = createClient({ fetch: async () => { calls += 1; throw new TypeError("Network unavailable"); } });
  assert.equal(await readAuthoringSessionAfterDisconnect(failed, "session-1"), undefined);
  assert.equal(calls, 2);
});
