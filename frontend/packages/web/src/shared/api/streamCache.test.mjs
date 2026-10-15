import assert from "node:assert/strict";
import { afterEach, test } from "node:test";
import { QueryClient } from "@tanstack/react-query";
import { applyStreamBatch, applyStreamEvent, clearStreamAct, clearStreamScope, replayRecent } from "./streamCache.ts";
import { qk } from "./qk.ts";
import { insertEventIntoScreen, insertEventsIntoScreen, removeRunEvents } from "../../../../domain/src/screen.ts";
const ops = { qk, insertEventIntoScreen, insertEventsIntoScreen, removeRunEvents };
const qc = () => new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } });
const screen = () => ({ channel_id: "ch", branch_id: "b", acts: [{ act: { id: "act", depth: 1, status: "draft" }, events: [] }] });
const event = (type, payload, run = "r1", act = "act") => ({ type, data: { id: crypto.randomUUID(), channel_id: "ch", act_id: act, run_id: run, payload } });
const appended = (run = "r1") => event("event.appended", { id: `ev-${run}`, act_id: "act", run_id: run, seq: 1, kind: "speech", content: { text: "台词" } }, run);
const apply = (client, value, seat = "author") => applyStreamEvent(client, "ch", seat, value, {}, ops);
afterEach(() => { clearStreamScope("ch", "author"); clearStreamScope("ch", "seat"); });

for (const status of ["failed", "cancelled"]) test(`${status}: stale snapshots and late appended events cannot resurrect rolled back text`, () => {
  const client = qc(), key = qk.screen("ch", "b", "author");
  client.setQueryData(key, screen()); apply(client, appended());
  assert.equal(client.getQueryData(key).acts[0].events.length, 1);
  apply(client, event(`run.${status}`, { id: "r1", act_id: "act", status }));
  const stale = screen(); stale.acts[0].events.push(appended().data.payload);
  client.setQueryData(key, stale); replayRecent(client, key, ops); apply(client, appended());
  assert.deepEqual(client.getQueryData(key).acts[0].events, []); client.clear();
});
test("summary failure preserves already performed events", () => {
  const client = qc(), key = qk.screen("ch", "b", "author"); client.setQueryData(key, screen());
  apply(client, appended()); apply(client, event("run.failed", { id: "r1", act_id: "act", status: "failed", error: { stage: "summary" } }));
  client.setQueryData(key, screen()); replayRecent(client, key, ops);
  assert.equal(client.getQueryData(key).acts[0].events.length, 1); client.clear();
});
test("late progress and awaiting cannot overwrite a terminal run", () => {
  const client = qc(); apply(client, event("run.succeeded", { id: "r1", act_id: "act", status: "succeeded" }));
  apply(client, event("run.awaiting_human", { seat_id: "seat", options: [] })); apply(client, event("run.progress", { seat_id: "seat", round: 4 }));
  assert.equal(client.getQueryData(qk.awaiting("ch", "author")), null); assert.equal(client.getQueryData(qk.runProgress("ch", "author")), null); client.clear();
});
test("an old run completion does not clear the next run's waiting state", () => {
  const client = qc(); apply(client, event("run.awaiting_human", { seat_id: "seat", options: [] }, "r2"));
  apply(client, event("run.succeeded", { id: "r1", act_id: "act", status: "succeeded" }));
  assert.equal(client.getQueryData(qk.awaiting("ch", "author")).runId, "r2"); client.clear();
});
test("replay never crosses an identity boundary, and redo clears the act buffer", () => {
  const client = qc(), author = qk.screen("ch", "b", "author"), seat = qk.screen("ch", "b", "seat");
  client.setQueryData(author, screen()); client.setQueryData(seat, screen()); apply(client, appended()); replayRecent(client, seat, ops);
  assert.deepEqual(client.getQueryData(seat).acts[0].events, []);
  clearStreamAct("ch", "act"); client.setQueryData(author, screen()); replayRecent(client, author, ops);
  assert.deepEqual(client.getQueryData(author).acts[0].events, []); client.clear();
});
test("identity-sensitive resources cannot share a cache entry", () => {
  for (const key of [qk.entities("w", undefined, "seat"), qk.channel("ch", "seat"), qk.world("w", "seat"), qk.media("w", "seat")]) assert.ok(key.includes("seat"));
  assert.notDeepEqual(qk.entities("w", undefined, "author"), qk.entities("w", undefined, "seat"));
});

test("cache-success replay is idempotent with real QueryClient notifications", () => {
  const client = qc(), key = qk.screen("ch", "b", "author");
  const off = client.getQueryCache().subscribe((change) => { if (change.type === "updated" && change.action.type === "success" && change.query.queryKey[0] === "screen") replayRecent(client, change.query.queryKey, ops); });
  client.setQueryData(key, screen()); apply(client, appended()); apply(client, event("run.cancelled", { id: "r1", status: "cancelled" })); client.setQueryData(key, screen());
  assert.deepEqual(client.getQueryData(key).acts[0].events, []); off(); client.clear();
});
test("one realtime batch publishes one screen change for 5000 ordered events", () => {
  const client = qc(), key = qk.screen("ch", "b", "author"); client.setQueryData(key, screen()); let writes = 0;
  const off = client.getQueryCache().subscribe((change) => { if (change.type === "updated" && change.action.type === "success" && change.query.queryKey[0] === "screen") writes++; });
  const messages = Array.from({ length: 5000 }, (_, index) => { const message = appended(); message.data.payload.id = `ev-${index}`; message.data.payload.seq = 5000 - index; return message; });
  applyStreamBatch(client, "ch", "author", messages, {}, ops);
  const events = client.getQueryData(key).acts[0].events;
  assert.equal(events.length, 5000); assert.equal(events[0].seq, 1); assert.equal(events.at(-1).seq, 5000); assert.equal(writes, 1); off(); client.clear();
});

test("a late different run cannot replace the active run's progress or waiting", () => {
  const client = qc(); client.setQueryData(qk.act("act", "author"), { runs: [{ id: "r2", status: "running" }] });
  apply(client, event("run.awaiting_human", { seat_id: "seat", options: [] }, "r2"));
  apply(client, event("run.awaiting_human", { seat_id: "other", options: [] }, "r1"));
  apply(client, event("run.progress", { seat_id: "other", round: 1 }, "r1"));
  assert.equal(client.getQueryData(qk.awaiting("ch", "author")).runId, "r2");
  assert.equal(client.getQueryData(qk.runProgress("ch", "author")), undefined); client.clear();
});

const runId = (order) => `run_${String(order).padStart(26, "0")}`;
const started = (order, act = "act") => event("run.started", { id: runId(order), act_id: act, status: "running" }, runId(order), act);

test("run identity survives an absent act cache and rejects delayed started, progress and waiting", () => {
  const client = qc();
  apply(client, started(2));
  apply(client, event("run.awaiting_human", { seat_id: "current", options: [] }, runId(2)));
  const delayed = started(1);
  delayed.data.ts = "2099-01-01T00:00:00Z"; // Mapping time cannot make an older run current.
  apply(client, delayed);
  apply(client, event("run.awaiting_human", { seat_id: "old", options: [] }, runId(1)));
  apply(client, event("run.progress", { seat_id: "old", round: 9 }, runId(1)));
  assert.equal(client.getQueryData(qk.act("act", "author")), undefined);
  assert.equal(client.getQueryData(qk.awaiting("ch", "author")).runId, runId(2));
  assert.equal(client.getQueryData(qk.runProgress("ch", "author")), undefined);
  client.clear();
});

test("a newer run clears the previous wait and survives stale or removed HTTP act data", () => {
  const client = qc();
  apply(client, started(1));
  apply(client, event("run.awaiting_human", { seat_id: "old", options: [] }, runId(1)));
  client.setQueryData(qk.act("act", "author"), { runs: [{ id: runId(2), status: "running" }] });
  apply(client, started(2));
  assert.equal(client.getQueryData(qk.awaiting("ch", "author")), null);
  client.setQueryData(qk.act("act", "author"), { runs: [{ id: runId(1), status: "running" }] });
  apply(client, event("run.progress", { seat_id: "current", round: 2 }, runId(2)));
  client.removeQueries({ queryKey: qk.act("act", "author"), exact: true });
  apply(client, started(1));
  apply(client, event("run.progress", { seat_id: "old", round: 1 }, runId(1)));
  assert.equal(client.getQueryData(qk.runProgress("ch", "author")).runId, runId(2));
  client.clear();
});

test("run ordering remains separate for each act and viewer and is cleared with its scope", () => {
  const client = qc();
  apply(client, started(2));
  apply(client, started(1, "other-act"));
  apply(client, event("run.awaiting_human", { seat_id: "other-act-seat", options: [] }, runId(1), "other-act"));
  apply(client, started(1), "seat");
  apply(client, event("run.awaiting_human", { seat_id: "viewer-seat", options: [] }, runId(1)), "seat");
  assert.equal(client.getQueryData(qk.awaiting("ch", "author")).actId, "other-act");
  assert.equal(client.getQueryData(qk.awaiting("ch", "seat")).runId, runId(1));
  clearStreamScope("ch", "author");
  apply(client, event("run.awaiting_human", { seat_id: "fresh-scope", options: [] }, runId(1)));
  assert.equal(client.getQueryData(qk.awaiting("ch", "author")).seatId, "fresh-scope");
  client.clear();
});

test("a cached newer completed run also rejects older activity before a started frame arrives", () => {
  const client = qc();
  client.setQueryData(qk.act("act", "author"), { runs: [{ id: runId(2), status: "succeeded" }] });
  apply(client, started(1));
  apply(client, event("run.awaiting_human", { seat_id: "old", options: [] }, runId(1)));
  assert.equal(client.getQueryData(qk.awaiting("ch", "author")), undefined);
  assert.deepEqual(client.getQueryData(qk.act("act", "author")).runs, [{ id: runId(2), status: "succeeded" }]);
  client.clear();
});
test("voice status pushes invalidate the channel's voice lines instead of polling", () => {
  const client = qc();
  client.setQueryData([...qk.voiceLines("ch"), "author", "act", "rev"], []);
  client.setQueryData([...qk.voiceLines("other"), "author", "act", "rev"], []);
  apply(client, { type: "voice.changed", data: { id: "frm_1", channel_id: "ch", payload: { event_ids: ["ev-1"] } } });
  assert.equal(client.getQueryState([...qk.voiceLines("ch"), "author", "act", "rev"]).isInvalidated, true);
  assert.equal(client.getQueryState([...qk.voiceLines("other"), "author", "act", "rev"]).isInvalidated, false);
  client.clear();
});

const draft = (unit, block, kind, text, { run = "r1", seat = "seat-a" } = {}) => event("block.draft", { unit_id: unit, block_id: block, kind, author: seat ? { seat_id: seat } : { role: "driver" }, recipient_seat_id: null, sub_channel_id: null, sub_kind: null, text }, run);
const landed = (kind, { run = "r1", seat = "seat-a", id = `ev-${run}-${seat}-${kind}` } = {}) => event("event.appended", { id, act_id: "act", run_id: run, seq: 1, kind, author: seat ? { seat_id: seat } : { role: "driver" }, content: { text: "台词" } }, run);
const live = (client, seat = "author") => client.getQueryData(qk.liveBlocks("ch", seat)) ?? [];
test("a block grows in place, its unit gives way to the landed events, and late frames stay gone", () => {
  const client = qc(); client.setQueryData(qk.screen("ch", "b", "author"), screen());
  apply(client, draft("u1", "inner:0", "inner_monologue", "他在")); apply(client, draft("u1", "speech", "speech", "你先")); apply(client, draft("u1", "speech", "speech", "你先说吧"));
  assert.deepEqual(live(client).map((b) => [b.blockId, b.text, b.authorSeatId, b.actId]), [["inner:0", "他在", "seat-a", "act"], ["speech", "你先说吧", "seat-a", "act"]]);
  applyStreamBatch(client, "ch", "author", [landed("inner_monologue"), landed("speech")], {}, ops);
  assert.deepEqual(live(client), []);
  apply(client, draft("u1", "speech", "speech", "你先说吧。"));
  assert.deepEqual(live(client), [], "a late frame of a landed unit stays gone"); client.clear();
});
test("a run keeps one unit; another seat's line or a driver note does not settle it; the run's end clears it", () => {
  const client = qc(); client.setQueryData(qk.screen("ch", "b", "author"), screen());
  apply(client, draft("u0", "narration", "narration", "雾起", { seat: null })); apply(client, draft("u1", "speech", "speech", "第一句"));
  assert.deepEqual(live(client).map((b) => b.unitId), ["u1"], "a new unit replaces the run's previous one");
  applyStreamBatch(client, "ch", "author", [landed("speech", { seat: "seat-b" }), landed("narration", { seat: null })], {}, ops);
  assert.deepEqual(live(client).map((b) => b.unitId), ["u1"]);
  apply(client, event("run.cancelled", { id: "r1", act_id: "act", status: "cancelled" }));
  assert.deepEqual(live(client), []);
  apply(client, draft("u2", "speech", "speech", "迟到的一帧"));
  assert.deepEqual(live(client), [], "a terminal run accepts no drafts"); client.clear();
});
test("driver-written blocks settle on their own kind; resync drops drafts; each viewer keeps its own", () => {
  const client = qc(); client.setQueryData(qk.screen("ch", "b", "author"), screen());
  apply(client, draft("d1", "direction_note", "direction_note", "先看清退路", { seat: null }));
  applyStreamBatch(client, "ch", "author", [landed("narration", { seat: null })], {}, ops);
  assert.equal(live(client).length, 1);
  applyStreamBatch(client, "ch", "author", [landed("direction_note", { seat: null })], {}, ops);
  assert.deepEqual(live(client), []);
  apply(client, draft("u3", "speech", "speech", "作者看到")); apply(client, draft("u3", "speech", "speech", "席位看到"), "seat");
  assert.equal(live(client, "seat")[0].text, "席位看到");
  apply(client, { type: "stream.resync", data: { reason: "evicted" } });
  assert.deepEqual(live(client), []); assert.equal(live(client, "seat").length, 1); client.clear();
});
