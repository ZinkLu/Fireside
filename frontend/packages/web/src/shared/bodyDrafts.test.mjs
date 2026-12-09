import assert from "node:assert/strict";
import { test } from "node:test";
import { createBodyDraftStore, memoryDraftBackend } from "./bodyDrafts.ts";

const bytes = (...values) => Uint8Array.from(values);

function memoryStorage(entries = {}) {
  const values = new Map(Object.entries(entries));

  return { values, getItem: (key) => values.get(key) ?? null, removeItem: (key) => { values.delete(key); } };
}

test("each page keeps its own record and stores only the latest of a burst of writes", async () => {
  const backend = memoryDraftBackend();
  const first = createBodyDraftStore(backend);
  const second = createBodyDraftStore(backend);
  const puts = [];
  const put = backend.put;
  backend.put = (record) => { puts.push([...record.update]);

 return put(record); };

  first.write("author:wld_1:ent_1", bytes(1));
  first.write("author:wld_1:ent_1", bytes(1, 2));
  first.write("author:wld_1:ent_1", bytes(1, 2, 3));
  second.write("author:wld_1:ent_1", bytes(9));
  await Promise.all([first.idle(), second.idle()]);
  first.write("author:wld_1:ent_1", bytes(4));
  await first.idle();
  first.write("author:wld_1:ent_1", bytes(1, 2, 3));
  await first.idle();

  const records = [...backend.records.values()];
  assert.equal(records.length, 2);
  assert.ok(records.every((record) => record.update instanceof Uint8Array));
  // A burst of writes reaches storage as its newest value.
  assert.deepEqual(puts, [[1, 2, 3], [9], [4], [1, 2, 3]]);
  const loaded = await first.load("author:wld_1:ent_1");
  assert.deepEqual(loaded.map((draft) => [...draft.update]).sort(), [[1, 2, 3], [9]]);
  assert.deepEqual([...first.keys()], ["author:wld_1:ent_1"]);

  first.write("author:wld_1:ent_1", null);
  await first.idle();
  assert.deepEqual([...backend.records.values()].map((record) => [...record.update]), [[9]]);
});

test("settling removes merged drafts unless their writer rewrote them, and sets aside drafts that cannot merge", async () => {
  const backend = memoryDraftBackend();
  const tab = createBodyDraftStore(backend);
  const crashed = createBodyDraftStore(backend);
  tab.write("k", bytes(1));
  crashed.write("k", bytes(2));
  crashed.write("other", bytes(3));
  await Promise.all([tab.idle(), crashed.idle()]);

  const reader = createBodyDraftStore(backend);
  const found = await reader.load("k");
  assert.equal(found.length, 2);
  // The live tab writes again after the reader loaded its record; the reader must not remove the newer one.
  tab.write("k", bytes(1, 1));
  await tab.idle();
  reader.settle(found);
  await reader.idle();
  assert.deepEqual([...backend.records.values()].map((record) => [record.key, [...record.update]]), [["k", [1, 1]], ["other", [3]]]);

  const [other] = await reader.load("other");
  reader.settle([other], "corrupt");
  reader.setAside("k", bytes(7), "stale");
  await reader.idle();
  assert.deepEqual((await reader.problems("other")), ["corrupt"]);
  assert.deepEqual((await reader.problems("k")), ["stale"]);
  assert.deepEqual([...reader.keys()].sort(), ["k"]);
  reader.dismiss("other");
  await reader.idle();
  assert.deepEqual(await reader.problems("other"), []);
});

test("a record with unreadable bytes loads with no update", async () => {
  const backend = memoryDraftBackend();
  backend.records.set("k|old", { id: "k|old", key: "k", update: "not bytes", stamp: "old:1" });
  const store = createBodyDraftStore(backend);
  const [draft] = await store.load("k");
  assert.equal(draft.update, null);
  assert.deepEqual([...store.keys()], ["k"]);
});

test("pending updates kept in session storage by earlier versions move into the draft store", async () => {
  const backend = memoryDraftBackend();
  const storage = memoryStorage({ "fireside.document-body": JSON.stringify({ "author:wld_1:ent_1": "AQID", broken: "%%%" }) });
  const store = createBodyDraftStore(backend, storage);
  const [draft] = await store.load("author:wld_1:ent_1");
  assert.deepEqual([...draft.update], [1, 2, 3]);
  assert.equal(storage.values.has("fireside.document-body"), false);
  assert.deepEqual([...store.keys()], ["author:wld_1:ent_1"]);
});

test("subscribers hear about drafts and unsynced documents; forgetting a document removes everything", async () => {
  const backend = memoryDraftBackend();
  const store = createBodyDraftStore(backend);
  await store.idle();
  let heard = 0;
  const stop = store.subscribe(() => { heard += 1; });
  const before = store.keys();
  store.write("k", bytes(1));
  assert.notEqual(store.keys(), before);
  assert.equal(heard, 1);
  // Rewriting a draft every keystroke changes nothing a subscriber shows: no notice, and the same snapshot.
  const held = store.keys();
  store.write("k", bytes(2));
  await store.idle();
  store.write("k", bytes(3));
  assert.equal(store.keys(), held);
  assert.equal(heard, 1);
  store.setUnsynced("k", true);
  store.setUnsynced("k", true);
  assert.deepEqual([...store.unsynced()], ["k"]);
  assert.equal(heard, 2);
  store.setAside("k", bytes(2), "stale");
  await store.idle();
  assert.equal(heard, 3);
  store.forget("k");
  await store.idle();
  assert.equal(backend.records.size, 0);
  assert.equal(backend.aside.size, 0);
  assert.deepEqual([...store.keys()], []);
  store.setUnsynced("k", false);
  assert.deepEqual([...store.unsynced()], []);
  assert.equal(heard, 4);
  stop();
  store.write("j", bytes(1));
  assert.equal(heard, 4);
});

test("a failing storage operation costs only that record", async () => {
  const backend = memoryDraftBackend();
  const store = createBodyDraftStore(backend);
  const put = backend.put;
  backend.put = () => Promise.reject(new Error("quota exceeded"));
  store.write("k", bytes(1));
  await store.idle();
  backend.put = put;
  store.write("j", bytes(2));
  await store.idle();
  assert.deepEqual([...backend.records.keys()].map((id) => id.split("|")[0]), ["j"]);
});
