import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";

registerHooks({ resolve(specifier, context, nextResolve) {
  if (specifier.startsWith("./") && !/\.[a-z]+$/.test(specifier)) return nextResolve(`${specifier}.ts`, context);
  return nextResolve(specifier, context);
} });
const { followAuthoringReply, newReplyId, readAuthoringSessionAfterDisconnect, streamAuthoringMessage } = await import("./authoring.ts");
const { createClient } = await import("./client.ts");
const { ApiError } = await import("./errors.ts");

// 守护的不变式（创作助手回复经实时连接、在服务端后台生成；后端见 fireside_server/authoring_replies.py）：
// 1. 先订阅这段对话，再发 authoring.send：服务端按序处理，这条回复的帧不会漏；只认自己 reply_id 的帧。
// 2. status / answer 交给调用方；complete 返回这一轮；error 以服务端的 code / detail 拒绝。
// 3. 断线重连后的快照补齐累计正文；resync、空闲超时都先重读对话详情：服务端还在生成就接着等，否则按断线处理。
// 4. 调用方中止只停止等待，不会让服务端停止生成。

const input = { content: "检查人物关系", mode: "ask", web_search: false };
const result = {
  session: { id: "session-1", world_id: "world-1", title: "检查人物关系", loop: "codex", created_at: "2026-10-14T00:00:00Z", updated_at: "2026-10-14T00:01:00Z" },
  message: { id: "message-2", session_id: "session-1", role: "assistant", content: "人物关系清晰。", citations: [], created_at: "2026-10-14T00:01:00Z" },
  proposal: null,
};
const state = (status, extra = {}) => ({ reply_id: "reply-1", status, content: input.content, status_message: "", answer: "", started_at: "2026-10-14T00:00:00Z", ...extra });

function fakeRealtime() {
  const rt = {
    subs: [],
    sent: [],
    subscribe(topic, _opts, handler) {
      const sub = { topic, handler, state: "open", closed: false, listeners: new Set(),
        onState(cb) { sub.listeners.add(cb); return () => sub.listeners.delete(cb); },
        close() { sub.closed = true; } };
      rt.subs.push(sub);
      return sub;
    },
    sendReply(message) {
      rt.sent.push(message);
      return new Promise((resolve, reject) => { rt.ack = resolve; rt.nack = reject; });
    },
    cancelReply(replyId) { rt.sent.push({ type: "authoring.cancel", reply_id: replyId }); },
    deliver(type, data) { rt.subs.at(-1).handler({ type, data }); },
  };
  return rt;
}
const frame = (type, payload, replyId = "reply-1") => [type, { session_id: "session-1", reply_id: replyId, payload }];
const tick = () => new Promise((resolve) => { setImmediate(resolve); });

test("subscribes before sending, streams only its own reply, and resolves with the saved turn", async () => {
  const rt = fakeRealtime();
  const client = createClient();
  const received = [];
  const pending = streamAuthoringMessage(client, rt, "session-1", input, (event) => { received.push(event); }, { replyId: "reply-1" });
  assert.deepEqual(rt.subs[0].topic, { kind: "authoring", id: "session-1" });
  assert.deepEqual(rt.sent, [{ type: "authoring.send", reply_id: "reply-1", session_id: "session-1", message: input }]);
  rt.ack({ type: "accepted", reply_id: "reply-1", reply: state("running") });
  await tick();
  rt.deliver(...frame("reply.status", { message: "正在读取资料…" }));
  rt.deliver(...frame("reply.answer", { content: "别的回复" }, "reply-0"));
  rt.deliver(...frame("reply.answer", { content: "人物" }));
  rt.deliver(...frame("reply.answer", { content: "人物关系清晰。" }));
  rt.deliver(...frame("reply.complete", result));
  assert.deepEqual(await pending, result);
  assert.deepEqual(received, [
    { type: "status", message: "正在读取资料…" },
    { type: "answer", content: "人物" },
    { type: "answer", content: "人物关系清晰。" },
  ]);
  assert.equal(rt.subs[0].closed, true);
});

test("a server error keeps already delivered text and rejects with the server's code", async () => {
  const rt = fakeRealtime();
  const received = [];
  const pending = streamAuthoringMessage(createClient(), rt, "session-1", input, (event) => { received.push(event); }, { replyId: "reply-1" });
  rt.deliver(...frame("reply.answer", { content: "已经收到的部分正文" }));
  rt.deliver(...frame("reply.error", { code: "E_PROVIDER_UNAVAILABLE", detail: "模型连接中断" }));
  await assert.rejects(pending, { code: "E_PROVIDER_UNAVAILABLE", detail: "模型连接中断" });
  assert.deepEqual(received, [{ type: "answer", content: "已经收到的部分正文" }]);
  assert.equal(rt.sent.length, 1);
});

test("a refused send rejects with the server error", async () => {
  const rt = fakeRealtime();
  const pending = streamAuthoringMessage(createClient(), rt, "session-1", input, () => undefined, { replyId: "reply-1" });
  rt.nack(new ApiError({ code: "E_AUTHORING_CONFLICT", status: 0, detail: "上一条回复还在生成，请稍候" }));
  await assert.rejects(pending, { code: "E_AUTHORING_CONFLICT" });
});

test("after reconnecting, the snapshot fills in the missed answer and a finished snapshot resolves", async () => {
  const rt = fakeRealtime();
  const received = [];
  const pending = followAuthoringReply(createClient(), rt, "session-1", "reply-1", (event) => { received.push(event); });
  assert.deepEqual(rt.sent, []);
  rt.deliver("reply.snapshot", { session_id: "session-1", reply_id: "reply-1", payload: state("running", { status_message: "正在查资料…", answer: "断线期间写好的" }) });
  rt.deliver("reply.snapshot", { session_id: "session-1", reply_id: "reply-1", payload: state("succeeded", { result }) });
  assert.deepEqual(await pending, result);
  assert.deepEqual(received, [{ type: "status", message: "正在查资料…" }, { type: "answer", content: "断线期间写好的" }]);
});

test("a resync re-reads the session: still generating keeps waiting, gone rejects as a disconnect", async () => {
  const rt = fakeRealtime();
  let latest = state("running", { answer: "还在写" });
  let reads = 0;
  const client = createClient({ fetch: async (url) => {
    reads += 1;
    assert.equal(url, "/api/v1/authoring/sessions/session-1");
    return Response.json({ session: result.session, messages: [], proposals: [], latest_reply: latest });
  } });
  const received = [];
  let settled = false;
  const pending = followAuthoringReply(client, rt, "session-1", "reply-1", (event) => { received.push(event); });
  pending.catch(() => undefined).finally(() => { settled = true; });
  rt.deliver("stream.resync", { reason: "evicted" });
  await tick();
  await tick();
  assert.equal(settled, false);
  assert.deepEqual(received, [{ type: "answer", content: "还在写" }]);
  latest = null; // 进程重启：服务端已不记得这条
  rt.deliver("stream.resync", { reason: "restarted" });
  await assert.rejects(pending, { code: "C_NETWORK" });
  assert.equal(reads, 2);
});

test("a snapshot of another reply after acceptance triggers a re-read instead of waiting forever", async () => {
  const rt = fakeRealtime();
  const client = createClient({ fetch: async () => Response.json({ session: result.session, messages: [], proposals: [], latest_reply: null }) });
  const pending = streamAuthoringMessage(client, rt, "session-1", input, () => undefined, { replyId: "reply-1" });
  // 订阅确认时的快照（发送前）属于上一条回复：忽略
  rt.deliver("reply.snapshot", { session_id: "session-1", reply_id: "reply-0", payload: state("succeeded", { reply_id: "reply-0" }) });
  rt.ack({ type: "accepted", reply_id: "reply-1", reply: state("running") });
  await tick();
  rt.deliver("reply.snapshot", { session_id: "session-1", reply_id: null, payload: null });
  await assert.rejects(pending, { code: "C_NETWORK" });
});

test("idle timeout re-reads before giving up, and an unreachable server rejects with C_TIMEOUT", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const rt = fakeRealtime();
  const client = createClient({ timeoutMs: 1000, fetch: async () => { throw new TypeError("Network unavailable"); } });
  const pending = followAuthoringReply(client, rt, "session-1", "reply-1", () => undefined);
  t.mock.timers.tick(1000);
  await assert.rejects(pending, { code: "C_TIMEOUT" });
});

test("caller abort only stops waiting; the server keeps generating", async () => {
  const rt = fakeRealtime();
  const controller = new AbortController();
  const pending = streamAuthoringMessage(createClient(), rt, "session-1", input, () => undefined, { signal: controller.signal, replyId: "reply-1" });
  controller.abort();
  await assert.rejects(pending, { name: "AbortError" });
  assert.deepEqual(rt.sent.map((m) => m.type), ["authoring.send"]);
  assert.equal(rt.subs[0].closed, true);
});

test("a closed realtime subscription rejects with its error", async () => {
  const rt = fakeRealtime();
  const pending = followAuthoringReply(createClient(), rt, "session-1", "reply-1", () => undefined);
  for (const cb of rt.subs[0].listeners) cb("closed", { attempt: 0, error: new ApiError({ code: "E_VISIBILITY_DENIED", status: 0 }) });
  await assert.rejects(pending, { code: "E_VISIBILITY_DENIED" });
});

test("reply ids are unique and usable outside secure contexts", () => {
  const ids = new Set(Array.from({ length: 50 }, () => newReplyId()));
  assert.equal(ids.size, 50);
  for (const id of ids) assert.match(id, /^reply-[0-9a-f]{32}$/);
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
  const detail = { session: result.session, messages: [result.message], proposals: [], latest_reply: null };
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
