import assert from "node:assert/strict";
import { test } from "node:test";
import { chronicleEntries, filterChronicle, selectedChronicleEntry } from "./eventChronicleModel.ts";

const speech = { id: "speech", seq: 3, kind: "speech", author: { seat_id: "a" }, content: { text: "今夜在码头见。" }, audience_seat_ids: ["a", "b"] };
const thought = { id: "thought", seq: 2, kind: "inner_monologue", author: { seat_id: "b" }, content: { text: "她真的会来吗？" }, audience_seat_ids: ["b"] };
const act = { id: "first", depth: 1, title: "邀约", scene: { place: "茶馆" } };
const authorName = (event) => event.author.seat_id === "a" ? "阿青" : "白鹿";
const empty = { search: "", kind: "", author: "", actId: "" };

test("orders by sequence without mutating the cached screen", () => {
  const screen = { acts: [{ act, events: [speech, thought] }] };
  assert.deepEqual(chronicleEntries(screen).map(({ event }) => event.id), ["thought", "speech"]);
  assert.deepEqual(screen.acts[0].events.map((event) => event.id), ["speech", "thought"]);
});

test("search combines scene context with type and author filters", () => {
  const entries = chronicleEntries({ acts: [{ act, events: [speech, thought] }] });
  assert.equal(filterChronicle(entries, { ...empty, search: "茶馆", kind: "speech", author: "a" }, authorName)[0].event.id, "speech");
  assert.equal(filterChronicle(entries, { ...empty, search: "阿青" }, authorName).length, 1);
  assert.equal(filterChronicle(entries, { ...empty, actId: "other" }, authorName).length, 0);
});

test("person filters refer to the record author, not its audience", () => {
  const entries = chronicleEntries({ acts: [{ act, events: [speech, thought] }] });
  assert.deepEqual(filterChronicle(entries, { ...empty, author: "b" }, authorName).map(({ event }) => event.id), ["thought"]);
});

test("view changes drop stale private selections and cannot synthesize hidden events", () => {
  const restricted = chronicleEntries({ acts: [{ act, events: [speech] }] });
  assert.equal(selectedChronicleEntry(restricted, "thought").event.id, "speech");
  assert.equal(filterChronicle(restricted, { ...empty, kind: "inner_monologue" }, authorName).length, 0);
  assert.equal(selectedChronicleEntry([], "thought"), undefined);
});
