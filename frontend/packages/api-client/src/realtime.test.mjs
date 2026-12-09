import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";

// Resolve extensionless TypeScript imports using bundler conventions.
registerHooks({ resolve(specifier, context, nextResolve) {
  if (specifier.startsWith("./") && !/\.[a-z]+$/.test(specifier)) return nextResolve(`${specifier}.ts`, context);

  return nextResolve(specifier, context);
} });

const { base64ToBytes, bytesToBase64, createRealtime, realtimeUrl } = await import("./realtime.ts");


class FakeSocket {
  static all = [];
  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.sent = [];
    FakeSocket.all.push(this);
  }
  send(data) { this.sent.push(JSON.parse(data)); }
  close() { this.drop(1000); }
  open() { this.readyState = 1; this.onopen?.(); }
  receive(message) { this.onmessage?.({ data: JSON.stringify(message) }); }
  drop(code = 1006, reason = "") {
    if (this.readyState === 3) return;
    this.readyState = 3;
    this.onclose?.({ code, reason });
  }
  types() { return this.sent.map((m) => m.type); }
}

function setup(t, options = {}) {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval", "Date"] });
  FakeSocket.all = [];
  const rt = createRealtime({ url: "ws://fireside.test/api/v1/ws", WebSocket: FakeSocket, ...options });

  const ready = (socket = FakeSocket.all.at(-1)) => {
    socket.open();
    socket.receive({ type: "ready", boot_id: "frm_boot" });

    return socket;
  };

  return { rt, ready, latest: () => FakeSocket.all.at(-1) };
}

test("connects on demand, authenticates first and subscribes only after ready", (t) => {
  const { rt, latest } = setup(t, { token: "guest-token" });
  assert.equal(FakeSocket.all.length, 0);
  const states = [];
  const sub = rt.subscribe({ kind: "game", id: "gam_1" }, {}, () => undefined);
  sub.onState((s) => { states.push(s); });
  const socket = latest();
  assert.equal(socket.url, "ws://fireside.test/api/v1/ws");
  socket.open();
  assert.deepEqual(socket.sent, [{ type: "auth", token: "guest-token" }]);
  socket.receive({ type: "ready", boot_id: "frm_boot" });
  assert.deepEqual(socket.sent[1], { type: "subscribe", sub: "s1", topic: { kind: "game", id: "gam_1" }, cursor: null });
  socket.receive({ type: "subscribed", sub: "s1" });
  assert.equal(sub.state, "open");
  assert.deepEqual(states, ["open"]);
  assert.equal(rt.bootId, "frm_boot");
  // An already-connected socket can register a second subscription immediately.
  rt.subscribe({ kind: "world", id: "wld_1" }, {}, () => undefined);
  assert.equal(FakeSocket.all.length, 1);
  assert.deepEqual(socket.sent.at(-1).topic, { kind: "world", id: "wld_1" });
});

test("events move the cursor, reconnect resubscribes with it, and resync clears it", (t) => {
  const { rt, ready, latest } = setup(t);
  const received = [];
  const sub = rt.subscribe({ kind: "game", id: "gam_1" }, {}, (e) => { received.push(e); });
  const first = ready();
  first.receive({ type: "subscribed", sub: "s1" });
  first.receive({ type: "event", sub: "s1", id: "frm_1", event: "event.appended", data: { channel_id: "chn_1", payload: { id: "evt_1" } } });
  first.receive({ type: "event", sub: "s1", event: "reply.answer", data: { payload: { content: "no ID" } } });
  first.receive({ type: "event", sub: "other", id: "frm_x", event: "event.appended", data: {} });
  assert.deepEqual(received.map((e) => [e.type, e.id, e.data.id]), [["event.appended", "frm_1", "frm_1"], ["reply.answer", undefined, undefined]]);
  assert.equal(sub.lastEventId, "frm_1");

  first.drop();
  assert.equal(rt.state, "reconnecting");
  assert.equal(sub.state, "reconnecting");
  t.mock.timers.tick(1300);
  const second = ready(latest());
  assert.notEqual(second, first);
  assert.equal(second.sent.find((m) => m.type === "subscribe").cursor, "frm_1");
  second.receive({ type: "subscribed", sub: "s1" });
  assert.equal(sub.state, "open");

  second.receive({ type: "resync", sub: "s1", reason: "restarted" });
  assert.deepEqual(received.at(-1), { type: "stream.resync", data: { reason: "restarted" } });
  second.drop();
  t.mock.timers.tick(1300);
  const third = ready(latest());
  assert.equal(third.sent.find((m) => m.type === "subscribe").cursor, null);
});

test("a resubscription without a cursor reports a resync so the gap is re-read", (t) => {
  const { rt, ready, latest } = setup(t);
  const received = [];
  rt.subscribe({ kind: "game", id: "gam_1" }, {}, (e) => { received.push(e); });
  const first = ready();
  first.receive({ type: "subscribed", sub: "s1" });
  assert.deepEqual(received, []);
  first.drop();
  t.mock.timers.tick(1300);
  const second = ready(latest());
  second.receive({ type: "subscribed", sub: "s1" });
  assert.deepEqual(received, [{ type: "stream.resync", data: { reason: "evicted" } }]);
});

test("authentication or origin refusal ends everything without reconnecting", (t) => {
  const { rt, latest } = setup(t);
  const errors = [];
  const sub = rt.subscribe({ kind: "game", id: "gam_1" }, {}, () => undefined);
  sub.onState((s, info) => { if (s === "closed") errors.push(info.error.code); });
  const reply = rt.sendReply({ type: "authoring.send", reply_id: "reply-0001", session_id: "aus_1", message: { content: "Hello" } });
  latest().open();
  latest().drop(4401, "auth");
  assert.deepEqual(errors, ["E_AUTH_REQUIRED"]);
  assert.equal(rt.state, "closed");
  t.mock.timers.tick(60_000);
  assert.equal(FakeSocket.all.length, 1);

  return assert.rejects(reply, { code: "E_AUTH_REQUIRED" });
});

test("an error for one subscription closes only that subscription", (t) => {
  const { rt, ready } = setup(t);
  const denied = rt.subscribe({ kind: "game", id: "gam_other" }, {}, () => undefined);
  const own = rt.subscribe({ kind: "game", id: "gam_own" }, {}, () => undefined);
  let error;
  denied.onState((s, info) => { if (s === "closed") error = info.error; });
  const socket = ready();
  socket.receive({ type: "error", sub: "s1", code: "E_VISIBILITY_DENIED", detail: "This game is outside the scope of this view." });
  socket.receive({ type: "subscribed", sub: "s2" });
  assert.equal(denied.state, "closed");
  assert.equal(error.code, "E_VISIBILITY_DENIED");
  assert.equal(own.state, "open");
  assert.equal(rt.state, "open");
});

test("an unacknowledged reply request is resent after reconnecting and resolves once accepted", async (t) => {
  const { rt, ready, latest } = setup(t);
  const message = { type: "authoring.send", reply_id: "reply-0001", session_id: "aus_1", message: { content: "Hello" } };
  const accepted = rt.sendReply(message);
  const first = ready();
  assert.deepEqual(first.sent.at(-1), message);
  first.drop();
  t.mock.timers.tick(1300);
  const second = ready(latest());
  assert.deepEqual(second.sent.filter((m) => m.type === "authoring.send"), [message]);
  second.receive({ type: "accepted", reply_id: "reply-0001", reply: { reply_id: "reply-0001", status: "running" } });
  assert.equal((await accepted).reply.status, "running");
  rt.cancelReply("reply-0001");
  assert.deepEqual(second.sent.at(-1), { type: "authoring.cancel", reply_id: "reply-0001" });
});

test("a silent connection is dropped by the heartbeat watchdog and reconnects", (t) => {
  const { rt, ready } = setup(t, { heartbeatTimeoutMs: 45_000 });
  rt.subscribe({ kind: "world", id: "wld_1" }, {}, () => undefined);
  const socket = ready();
  t.mock.timers.tick(40_000);
  socket.receive({ type: "heartbeat" });
  t.mock.timers.tick(40_000);
  assert.equal(socket.readyState, 1);
  t.mock.timers.tick(10_000);
  assert.equal(socket.readyState, 3);
  assert.equal(rt.state, "reconnecting");
});

test("closing a subscription unsubscribes; closing the connection ends every subscription", (t) => {
  const { rt, ready } = setup(t);
  const a = rt.subscribe({ kind: "world", id: "wld_1" }, {}, () => undefined);
  const b = rt.subscribe({ kind: "world", id: "wld_2" }, {}, () => undefined);
  const socket = ready();
  a.close();
  assert.deepEqual(socket.sent.at(-1), { type: "unsubscribe", sub: "s1" });
  rt.close();
  assert.equal(b.state, "closed");
  assert.equal(socket.readyState, 3);
  t.mock.timers.tick(60_000);
  assert.equal(FakeSocket.all.length, 1);
});

test("the realtime URL follows the page origin and scheme", () => {
  assert.equal(realtimeUrl("/api/v1", "http://localhost:5173/channels/x"), "ws://localhost:5173/api/v1/ws");
  assert.equal(realtimeUrl("/api/v1/", "https://fireside.example/"), "wss://fireside.example/api/v1/ws");
  assert.equal(realtimeUrl("https://other.example/api/v1", "http://localhost/"), "wss://other.example/api/v1/ws");
});

test("a stop pressed before the connection is ready is sent after the pending message, not dropped", async (t) => {
  const { rt, ready } = setup(t);
  const message = { type: "authoring.send", reply_id: "reply-0002", session_id: "aus_1", message: { content: "Hello" } };
  void rt.sendReply(message).catch(() => undefined);
  rt.cancelReply("reply-0002");
  const socket = ready();
  const sent = socket.sent.filter((m) => m.type.startsWith("authoring."));
  assert.deepEqual(sent, [message, { type: "authoring.cancel", reply_id: "reply-0002" }]);
  socket.drop();
  t.mock.timers.tick(1300);
  const again = ready();
  assert.deepEqual(again.sent.filter((m) => m.type === "authoring.cancel"), []);
});

function docHandlers(overrides = {}) {
  const calls = [];

  const handlers = {
    sync: (update, stored) => { calls.push(["sync", [...update], [...stored]]); },
    change: (update) => { calls.push(["change", [...update]]); },
    ack: (seq, stored) => { calls.push(["ack", seq, [...stored]]); },
    reset: () => { calls.push(["reset"]); },
    error: (error, info) => { calls.push(["error", error.code, info.fatal, info.seq]); },
    ...overrides,
  };

  return { handlers, calls };
}

const b64 = (bytes) => bytesToBase64(Uint8Array.from(bytes));

const docFrames = (socket, type) => socket.sent.filter((m) => m.type === type);

test("a document channel subscribes from its version, syncs, then pushes numbered updates and receives acks and changes", (t) => {
  const { rt, ready } = setup(t);
  const { handlers, calls } = docHandlers();
  const doc = rt.document("ent_1", () => undefined, handlers);
  assert.equal(doc.state, "connecting");
  const socket = ready();
  assert.deepEqual(docFrames(socket, "doc.subscribe"), [{ type: "doc.subscribe", sub: "d1", entity_id: "ent_1", version: null }]);
  // Nothing goes out before the server has answered the subscription.
  assert.equal(doc.push(Uint8Array.from([1])), undefined);
  assert.equal(doc.synced, false);

  socket.receive({ type: "doc.sync", sub: "d1", update: b64([1, 2]), version: b64([3]) });
  assert.equal(doc.state, "open");
  assert.equal(doc.synced, true);
  assert.equal(doc.push(Uint8Array.from([9, 9])), 0);
  assert.equal(doc.push(Uint8Array.from([8])), 1);
  assert.deepEqual(docFrames(socket, "doc.update"), [
    { type: "doc.update", sub: "d1", seq: 0, update: b64([9, 9]) },
    { type: "doc.update", sub: "d1", seq: 1, update: b64([8]) },
  ]);
  socket.receive({ type: "doc.ack", sub: "d1", seq: 1, version: b64([4]) });
  socket.receive({ type: "doc.change", sub: "d1", update: b64([5, 6]) });
  socket.receive({ type: "doc.change", sub: "d9", update: b64([7]) });
  assert.deepEqual(calls, [["sync", [1, 2], [3]], ["ack", 1, [4]], ["change", [5, 6]]]);
});

test("reconnecting resubscribes each document from its current version and holds pushes until the new sync", (t) => {
  const { rt, ready, latest } = setup(t);
  const { handlers, calls } = docHandlers();
  let version;
  const doc = rt.document("ent_1", () => version, handlers);
  const states = [];
  doc.onState((s) => { states.push(s); });
  const first = ready();
  first.receive({ type: "doc.sync", sub: "d1", update: b64([1]), version: b64([1]) });
  version = Uint8Array.from([7, 7]);

  first.drop();
  assert.equal(doc.state, "reconnecting");
  assert.equal(doc.synced, false);
  assert.equal(doc.push(Uint8Array.from([2])), undefined);
  t.mock.timers.tick(1300);
  const second = ready(latest());
  assert.deepEqual(docFrames(second, "doc.subscribe"), [{ type: "doc.subscribe", sub: "d1", entity_id: "ent_1", version: b64([7, 7]) }]);
  second.receive({ type: "doc.sync", sub: "d1", update: b64([2]), version: b64([7, 7]) });
  assert.equal(doc.push(Uint8Array.from([3])), 0);
  assert.deepEqual(states, ["open", "reconnecting", "open"]);
  assert.deepEqual(calls.map((c) => c[0]), ["sync", "sync"]);
});

test("a recoverable error resubscribes after a growing pause and ignores answers to earlier pushes", (t) => {
  const { rt, ready } = setup(t);
  const { handlers, calls } = docHandlers();
  const doc = rt.document("ent_1", () => Uint8Array.from([1]), handlers);
  const socket = ready();
  socket.receive({ type: "doc.sync", sub: "d1", update: "", version: b64([1]) });
  doc.push(Uint8Array.from([2]));
  doc.push(Uint8Array.from([3]));
  socket.receive({ type: "error", sub: "d1", seq: 0, code: "E_AUTHORING_CONFLICT", detail: "Out of sync", fatal: false });
  socket.receive({ type: "error", sub: "d1", seq: 1, code: "E_AUTHORING_CONFLICT", detail: "Out of sync", fatal: false });
  assert.deepEqual(calls, [["sync", [], [1]], ["error", "E_AUTHORING_CONFLICT", false, 0], ["error", "E_AUTHORING_CONFLICT", false, 1]]);
  assert.equal(doc.synced, false);
  assert.equal(doc.state, "open");
  assert.equal(doc.push(Uint8Array.from([4])), undefined);

  // One pause for the burst of failures, then one new subscription.
  t.mock.timers.tick(700);
  assert.equal(docFrames(socket, "doc.subscribe").length, 2);
  // Answers to the pushes made before the new subscription are stale.
  socket.receive({ type: "doc.ack", sub: "d1", seq: 1, version: b64([9]) });
  socket.receive({ type: "error", sub: "d1", seq: 1, code: "E_STORAGE_LOCKED", detail: "Busy", fatal: false });
  socket.receive({ type: "doc.sync", sub: "d1", update: "", version: b64([1]) });
  assert.equal(doc.push(Uint8Array.from([5])), 2);
  socket.receive({ type: "doc.ack", sub: "d1", seq: 2, version: b64([2]) });
  assert.deepEqual(calls.slice(3), [["sync", [], [1]], ["ack", 2, [2]]]);

  // Repeated failures without a sync in between back off further.
  socket.receive({ type: "error", sub: "d1", code: "E_INTERNAL", detail: "Request failed", fatal: false });
  t.mock.timers.tick(700);
  assert.equal(docFrames(socket, "doc.subscribe").length, 3);
  socket.receive({ type: "error", sub: "d1", code: "E_INTERNAL", detail: "Request failed", fatal: false });
  t.mock.timers.tick(700);
  assert.equal(docFrames(socket, "doc.subscribe").length, 3);
  t.mock.timers.tick(600);
  assert.equal(docFrames(socket, "doc.subscribe").length, 4);
});

test("a fatal document error ends only that channel, for good, and reports the error", (t) => {
  const { rt, ready, latest } = setup(t);
  const gone = docHandlers();
  const kept = docHandlers();
  const missing = rt.document("ent_gone", () => undefined, gone.handlers);
  const other = rt.document("ent_kept", () => undefined, kept.handlers);
  let closedWith;
  missing.onState((s, info) => { if (s === "closed") closedWith = info.error; });
  const socket = ready();
  socket.receive({ type: "doc.sync", sub: "d2", update: "", version: "" });
  socket.receive({ type: "error", sub: "d1", code: "E_NOT_FOUND", detail: "The document no longer exists", fatal: true });
  assert.deepEqual(gone.calls, [["error", "E_NOT_FOUND", true, undefined]]);
  assert.equal(missing.state, "closed");
  assert.equal(closedWith.code, "E_NOT_FOUND");
  assert.equal(missing.push(Uint8Array.from([1])), undefined);
  assert.equal(other.synced, true);

  // Neither a pause nor a reconnect brings the failed channel back.
  t.mock.timers.tick(60_000);
  assert.equal(docFrames(socket, "doc.subscribe").length, 2);
  socket.drop();
  t.mock.timers.tick(1300);
  const again = ready(latest());
  assert.deepEqual(docFrames(again, "doc.subscribe").map((m) => m.sub), ["d2"]);

  // An error that does not say it is recoverable is treated as final.
  again.receive({ type: "error", sub: "d2", seq: 0, code: "E_VALIDATION", detail: "Invalid update" });
  assert.equal(other.state, "closed");
  assert.deepEqual(kept.calls.at(-1), ["error", "E_VALIDATION", true, 0]);
});

test("a reset hands the client a clean start and subscribes again from its fresh version", (t) => {
  const { rt, ready } = setup(t);
  let version = Uint8Array.from([5]);
  const { handlers, calls } = docHandlers({ reset: () => { calls.push(["reset"]); version = undefined; } });
  const doc = rt.document("ent_1", () => version, handlers);
  const socket = ready();
  socket.receive({ type: "doc.sync", sub: "d1", update: "", version: b64([5]) });
  doc.push(Uint8Array.from([6]));
  socket.receive({ type: "doc.reset", sub: "d1" });
  assert.deepEqual(docFrames(socket, "doc.subscribe").at(-1), { type: "doc.subscribe", sub: "d1", entity_id: "ent_1", version: null });
  assert.equal(doc.push(Uint8Array.from([7])), undefined);
  // An answer from before the reset belongs to the replaced body.
  socket.receive({ type: "doc.ack", sub: "d1", seq: 0, version: b64([6]) });
  socket.receive({ type: "doc.sync", sub: "d1", update: b64([1]), version: b64([1]) });
  assert.deepEqual(calls, [["sync", [], [5]], ["reset"], ["sync", [1], [1]]]);
  assert.equal(doc.push(Uint8Array.from([8])), 1);
});

test("closing a channel unsubscribes it; a refused connection fails every document", (t) => {
  const { rt, ready, latest } = setup(t);
  const closed = docHandlers();
  const refused = docHandlers();
  const a = rt.document("ent_a", () => undefined, closed.handlers);
  const b = rt.document("ent_b", () => undefined, refused.handlers);
  const socket = ready();
  socket.receive({ type: "doc.sync", sub: "d1", update: "", version: "" });
  a.close();
  assert.deepEqual(socket.sent.at(-1), { type: "unsubscribe", sub: "d1" });
  assert.equal(a.state, "closed");
  socket.receive({ type: "doc.change", sub: "d1", update: b64([1]) });
  assert.deepEqual(closed.calls, [["sync", [], []]]);

  latest().drop(4401, "auth");
  assert.equal(b.state, "closed");
  assert.deepEqual(refused.calls, [["error", "E_AUTH_REQUIRED", true, undefined]]);
  const late = rt.document("ent_c", () => undefined, docHandlers().handlers);
  assert.equal(late.state, "closed");
});

test("document bytes round-trip through base64, including large payloads", () => {
  const bytes = Uint8Array.from({ length: 70_000 }, (_, i) => (i * 31) % 256);
  assert.deepEqual(base64ToBytes(bytesToBase64(bytes)), bytes);
  assert.equal(bytesToBase64(new Uint8Array()), "");
  assert.deepEqual(base64ToBytes(""), new Uint8Array());
  assert.equal(bytesToBase64(Uint8Array.from([0, 255, 128])), Buffer.from([0, 255, 128]).toString("base64"));
});
