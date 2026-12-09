import assert from "node:assert/strict";
import { test } from "node:test";
import { LoroDoc, VersionVector } from "loro-crdt";
import { createBodyDraftStore, memoryDraftBackend } from "../../shared/bodyDrafts.ts";
import { DocumentSession } from "./documentSession.ts";

const KEY = "author:wld_1:ent_1";

/** A stand-in for the server's room: a Loro document, the version it has stored, and the channels joined to it. */
class Room {
  constructor(text = "Lighthouse") {
    this.doc = new LoroDoc();

    if (text) {
      this.doc.getText("body").insert(0, text);
      this.doc.commit();
    }

    this.stored = this.doc.oplogVersion();
  }

  text() { return this.doc.getText("body").toString(); }

  /** Answer a (re)subscription the way the server does: what the client's version lacks, and the stored version. */
  sync(channel) {
    const version = channel.version();
    const update = version ? this.doc.export({ mode: "update", from: VersionVector.decode(version) }) : this.doc.export({ mode: "snapshot" });
    channel.synced = true;
    channel.setState("open");
    channel.handlers.sync(update, this.stored.encode());
  }

  /** Take the channel's pushes, store everything, and acknowledge the last one. */
  storeAndAck(channel) {
    for (const update of channel.pushed.splice(0)) this.doc.import(update);
    this.stored = this.doc.oplogVersion();
    channel.handlers.ack(channel.seq - 1, this.stored.encode());
  }

  /** Another author's edit, delivered to the channel but not stored yet. */
  remoteEdit(channel, text) {
    const other = new LoroDoc();
    other.import(this.doc.export({ mode: "snapshot" }));
    const before = other.oplogVersion();
    other.getText("body").insert(other.getText("body").length, text);
    other.commit();
    const update = other.export({ mode: "update", from: before });
    this.doc.import(update);
    channel.handlers.change(update);
  }
}

function harness(backend = memoryDraftBackend()) {
  const drafts = createBodyDraftStore(backend);
  const channels = [];
  let released = 0;

  const open = (version, handlers) => {
    const channel = {
      version, handlers, synced: false, closed: false, seq: 0, pushed: [], state: "connecting", listeners: new Set(),
      push(update) {
        if (!this.synced || this.closed) return undefined;
        this.pushed.push(update);
        this.seq += 1;

        return this.seq - 1;
      },
      onState(cb) { this.listeners.add(cb);

 return () => { this.listeners.delete(cb); }; },
      close() { this.closed = true; this.synced = false; },
      setState(state) { this.state = state; this.listeners.forEach((cb) => { cb(state); }); },
    };

    channels.push(channel);

    return channel;
  };

  const session = new DocumentSession({ key: KEY, drafts, createDoc: () => new LoroDoc(), open, onRelease: () => { released += 1; } });

  return { session, drafts, backend, channels, channel: () => channels.at(-1), released: () => released };
}

/** Let queued promise jobs and microtasks run. */
const settle = () => new Promise((resolve) => { setTimeout(resolve, 0); });

async function opened(h, room) {
  const stop = h.session.subscribe(() => undefined);
  await settle();
  room.sync(h.channel());

  return stop;
}

function type(session, text) {
  const body = session.doc.getText("body");
  body.insert(body.length, text);
  session.doc.commit();
}

const ownDrafts = (backend) => [...backend.records.values()];

test("acknowledgements of edits stored together carry one version; only the first one rewrites the draft", async () => {
  const room = new Room();
  const h = harness();
  await opened(h, room);
  type(h.session, " one");
  type(h.session, " two");
  await settle();
  const channel = h.channel();

  // The server stores both edits in one row, then acknowledges each of them with that row's version.
  for (const update of channel.pushed.splice(0)) room.doc.import(update);
  room.stored = room.doc.oplogVersion();
  const stored = room.stored.encode();
  type(h.session, " three");
  await settle();
  let writes = 0;
  const write = h.drafts.write;
  h.drafts.write = (...args) => { writes += 1; write(...args); };

  // Each acknowledgement is its own socket message, so each one arrives in a task of its own.
  channel.handlers.ack(0, stored);
  await settle();
  channel.handlers.ack(1, stored);
  await settle();
  await h.drafts.idle();

  assert.equal(writes, 1);
  assert.equal(h.session.snapshot().dirty, true);
  const [draft] = ownDrafts(h.backend);
  const replay = new LoroDoc();
  replay.import(room.doc.export({ mode: "snapshot" }));
  replay.import(draft.update);
  assert.equal(replay.getText("body").toString(), "Lighthouse one two three");
});

test("a local edit is sent at once and kept as a draft until the server stores it", async () => {
  const room = new Room();
  const h = harness();
  await opened(h, room);
  assert.equal(h.session.snapshot().ready, true);
  assert.equal(h.session.doc.getText("body").toString(), "Lighthouse");

  type(h.session, " at dusk");
  assert.equal(h.channel().pushed.length, 1);
  assert.equal(h.session.snapshot().dirty, true);
  assert.deepEqual([...h.drafts.unsynced()], [KEY]);
  await h.drafts.idle();
  await settle();
  const [draft] = ownDrafts(h.backend);
  assert.ok(draft.update instanceof Uint8Array);

  room.storeAndAck(h.channel());
  assert.equal(room.text(), "Lighthouse at dusk");
  assert.equal(h.session.snapshot().dirty, false);
  await settle();
  await h.drafts.idle();
  assert.equal(h.backend.records.size, 0);
  assert.deepEqual([...h.drafts.unsynced()], []);
});

test("the first edit of an empty document is delivered and acknowledged", async () => {
  const room = new Room("");
  const h = harness();
  await opened(h, room);
  assert.equal(h.channel().version(), undefined);
  type(h.session, "First line");
  room.storeAndAck(h.channel());
  assert.equal(room.text(), "First line");
  assert.equal(h.session.snapshot().dirty, false);
});

test("edits made while disconnected are sent after the next sync from the local version", async () => {
  const room = new Room();
  const h = harness();
  await opened(h, room);
  const channel = h.channel();
  channel.synced = false;
  channel.setState("reconnecting");
  assert.equal(h.session.snapshot().disconnected, true);

  type(h.session, " flickers");
  assert.equal(channel.pushed.length, 0);
  room.remoteEdit({ handlers: { change: () => undefined } }, " (annotated)");
  // The realtime client resubscribes from the session's version and receives only what it lacks.
  room.sync(channel);
  assert.equal(h.session.snapshot().disconnected, false);
  assert.equal(channel.pushed.length, 1);
  room.storeAndAck(channel);
  assert.equal(room.text(), h.session.doc.getText("body").toString());
  assert.match(room.text(), /flickers/);
  assert.match(room.text(), /annotated/);
  assert.equal(h.session.snapshot().dirty, false);
});

test("another author's edits update the document without making this page dirty", async () => {
  const room = new Room();
  const h = harness();
  await opened(h, room);
  room.remoteEdit(h.channel(), " and the harbor");
  assert.equal(h.session.doc.getText("body").toString(), "Lighthouse and the harbor");
  assert.equal(h.session.snapshot().dirty, false);
  await settle();
  await h.drafts.idle();
  assert.equal(h.backend.records.size, 0);
});

test("after a reload the stored draft is merged, sent, and removed once stored", async () => {
  const room = new Room();
  const backend = memoryDraftBackend();
  const before = harness(backend);
  await opened(before, room);
  type(before.session, " went dark");
  await settle();
  await before.drafts.idle();
  // The page goes away before the server stores the edit.
  assert.equal(backend.records.size, 1);

  const after = harness(backend);
  await opened(after, room);
  assert.equal(after.session.doc.getText("body").toString(), "Lighthouse went dark");
  assert.equal(after.session.snapshot().dirty, true);
  assert.equal(after.channel().pushed.length, 1);
  room.storeAndAck(after.channel());
  assert.equal(room.text(), "Lighthouse went dark");
  await settle();
  await after.drafts.idle();
  assert.equal(backend.records.size, 0);
  assert.equal(after.session.snapshot().dirty, false);
});

test("drafts of two tabs both survive and merge", async () => {
  const room = new Room();
  const backend = memoryDraftBackend();
  const left = harness(backend);
  const right = harness(backend);
  await opened(left, room);
  await opened(right, room);
  type(left.session, " north");
  type(right.session, " south");
  await settle();
  await Promise.all([left.drafts.idle(), right.drafts.idle()]);
  assert.equal(backend.records.size, 2);

  const next = harness(backend);
  await opened(next, room);
  const text = next.session.doc.getText("body").toString();
  assert.match(text, /north/);
  assert.match(text, /south/);
  room.storeAndAck(next.channel());
  assert.equal(room.text(), text);
});

test("unreadable and stale drafts are set aside and reported until dismissed", async () => {
  const room = new Room();
  const backend = memoryDraftBackend();
  backend.records.set(`${KEY}|a`, { id: `${KEY}|a`, key: KEY, update: "not bytes", stamp: "a:1" });
  backend.records.set(`${KEY}|b`, { id: `${KEY}|b`, key: KEY, update: Uint8Array.from([1, 2, 3, 4]), stamp: "b:1" });
  // Edits to a body the server no longer has: their dependencies are missing.
  const replaced = new LoroDoc();
  replaced.getText("body").insert(0, "Old body");
  replaced.commit();
  const base = replaced.oplogVersion();
  replaced.getText("body").insert(0, "Edited ");
  replaced.commit();
  backend.records.set(`${KEY}|c`, { id: `${KEY}|c`, key: KEY, update: replaced.export({ mode: "update", from: base }), stamp: "c:1" });

  const h = harness(backend);
  await opened(h, room);
  assert.equal(h.session.doc.getText("body").toString(), "Lighthouse");
  assert.equal(h.session.snapshot().draftProblem, "stale");
  await settle();
  await h.drafts.idle();
  assert.equal(backend.records.size, 0);
  assert.deepEqual([...backend.aside.values()].map((record) => record.problem).sort(), ["corrupt", "corrupt", "stale"]);

  // A later page reports them too, until the author dismisses them.
  const later = harness(backend);
  await opened(later, room);
  assert.equal(later.session.snapshot().draftProblem, "stale");
  later.session.dismissDraftProblem();
  assert.equal(later.session.snapshot().draftProblem, undefined);
  await later.drafts.idle();
  assert.equal(backend.aside.size, 0);
});

test("a reset starts over on a fresh document and sets aside edits the server had not stored", async () => {
  const room = new Room();
  const h = harness();
  await opened(h, room);
  type(h.session, " unsent");
  const channel = h.channel();
  const replacedDoc = h.session.doc;
  channel.synced = false;
  channel.handlers.reset();
  assert.notEqual(h.session.doc, replacedDoc);
  assert.deepEqual(h.session.snapshot(), { ready: false, dirty: false, disconnected: false, draftProblem: "stale", generation: 1 });
  // The channel resubscribes from the fresh document's version: nothing, so the server sends a snapshot.
  assert.equal(channel.version(), undefined);
  const restored = new Room("Original text");
  restored.sync(channel);
  assert.equal(h.session.doc.getText("body").toString(), "Original text");
  assert.equal(h.session.snapshot().ready, true);
  await settle();
  await h.drafts.idle();
  assert.equal(h.backend.records.size, 0);
  assert.deepEqual([...h.backend.aside.values()].map((record) => record.problem), ["stale"]);
});

test("a fatal error keeps the draft, stops sending and releases once nobody shows the document", async () => {
  const room = new Room();
  const h = harness();
  const stop = await opened(h, room);
  type(h.session, " lost");
  const failure = Object.assign(new Error("gone"), { code: "E_NOT_FOUND" });
  h.channel().handlers.error(failure, { fatal: true });
  assert.equal(h.session.snapshot().failure, failure);
  assert.deepEqual([...h.drafts.unsynced()], []);
  stop();
  await settle();
  assert.equal(h.released(), 1);
  await h.drafts.idle();
  assert.equal(h.backend.records.size, 1);
});

test("a recoverable error shows as disconnected until the next sync", async () => {
  const room = new Room();
  const h = harness();
  await opened(h, room);
  h.channel().synced = false;
  h.channel().handlers.error(Object.assign(new Error("busy"), { code: "E_STORAGE_LOCKED" }), { fatal: false });
  assert.equal(h.session.snapshot().disconnected, true);
  room.sync(h.channel());
  assert.equal(h.session.snapshot().disconnected, false);
});

test("the session keeps sending after the editor closes and releases once everything is stored", async () => {
  const room = new Room();
  const h = harness();
  const stop = await opened(h, room);
  type(h.session, " still sending");
  stop();
  await settle();
  assert.equal(h.released(), 0);
  assert.equal(h.channel().closed, false);
  room.storeAndAck(h.channel());
  assert.equal(h.released(), 1);
  assert.equal(h.channel().closed, true);
  assert.equal(h.session.released, true);
});

test("a body the server sends that cannot be read is fetched again on a new channel", async () => {
  const room = new Room();
  const h = harness();
  h.session.subscribe(() => undefined);
  await settle();
  const first = h.channel();
  first.synced = true;
  first.handlers.sync(Uint8Array.from([9, 9, 9]), room.stored.encode());
  assert.equal(first.closed, true);
  assert.equal(h.channels.length, 2);
  room.sync(h.channel());
  assert.equal(h.session.doc.getText("body").toString(), "Lighthouse");
});
