import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";

// Resolve extensionless TypeScript imports using bundler conventions.
registerHooks({ resolve(specifier, context, nextResolve) {
  if (specifier.startsWith("./") && !/\.[a-z]+$/.test(specifier)) return nextResolve(`${specifier}.ts`, context);

  return nextResolve(specifier, context);
} });

const { createRealtime, realtimeUrl } = await import("./realtime.ts");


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
