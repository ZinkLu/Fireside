import assert from "node:assert/strict";
import { test } from "node:test";
import { attributeShape, attributeText, keyNameProblem, parseAttributeNumber, renameKey, withKeyValue, withoutKey } from "./keyValues.ts";

const saved = () => ({ "type": "Tavern", "population": 1200, "appeared": false, "rumors": ["fire", "haunting"], "position": { x: 3, y: -1 }, "notes": null });

test("renaming keeps the value and the other properties, including complex ones", () => {
  const record = saved();
  const renamed = renameKey(record, "population", "  residents ");
  assert.deepEqual(Object.keys(renamed), ["type", "residents", "appeared", "rumors", "position", "notes"]);
  assert.equal(renamed["residents"], 1200);
  assert.equal(renamed["rumors"], record["rumors"]);
  assert.equal(renamed["position"], record["position"]);
  assert.equal(renamed["notes"], null);
  assert.deepEqual(record, saved(), "the input record is not modified");
});

test("a rename never overwrites another property or produces an empty name", () => {
  const record = saved();
  assert.equal(renameKey(record, "population", "type"), null);
  assert.equal(renameKey(record, "population", " type "), null);
  assert.equal(renameKey(record, "population", "   "), null);
  assert.equal(renameKey(record, "missing", "newName"), null);
  assert.deepEqual(renameKey(record, "population", " population "), record, "the same name after trimming changes nothing");
});

test("name problems are reported after trimming, and the row's own name is not a duplicate", () => {
  const record = saved();
  assert.equal(keyNameProblem(record, " ", "属性"), "属性名称不能为空");
  assert.equal(keyNameProblem(record, " type", "属性"), "已有名为「type」的属性");
  assert.equal(keyNameProblem(record, "type ", "属性", "type"), null);
  assert.equal(keyNameProblem(record, "faction", "属性"), null);
});

test("names that exist on every JavaScript object are ordinary names", () => {
  const empty = {};

  for (const name of ["constructor", "__proto__", "toString", "hasOwnProperty"]) {
    assert.equal(keyNameProblem(empty, name, "数值"), null, name);
    const added = withKeyValue(empty, name, "1d6");
    assert.deepEqual(Object.keys(added), [name]);
    assert.equal(Object.getPrototypeOf(added), Object.prototype);
    assert.deepEqual(JSON.parse(JSON.stringify(added)), JSON.parse(`{${JSON.stringify(name)}:"1d6"}`));
    assert.equal(keyNameProblem(added, name, "数值"), `已有名为「${name}」的数值`);
  }

  assert.equal(Object.prototype.polluted, undefined);
  // A record read from JSON may already carry these names as its own keys.
  const stored = JSON.parse('{"__proto__": {"polluted": true}, "hp": "40/40"}');
  const renamed = renameKey(stored, "__proto__", "prototype");
  assert.deepEqual(renamed, { "prototype": { polluted: true }, "hp": "40/40" });
  assert.equal(renamed.polluted, undefined);
  const back = renameKey(renamed, "prototype", "__proto__");
  assert.deepEqual(Object.keys(back), ["__proto__", "hp"]);
  assert.equal(back.polluted, undefined);
  assert.deepEqual(Object.keys(withoutKey(back, "__proto__")), ["hp"]);
  assert.equal({}.polluted, undefined);
});

test("setting and removing one property leaves the rest as they were", () => {
  const record = saved();
  const changed = withKeyValue(record, "appeared", true);
  assert.deepEqual(Object.keys(changed), Object.keys(record));
  assert.deepEqual({ ...changed, "appeared": false }, record);
  const added = withKeyValue(record, "faction", "Harbor office");
  assert.deepEqual(Object.keys(added).at(-1), "faction");
  const removed = withoutKey(record, "rumors");
  assert.deepEqual(Object.keys(removed), ["type", "population", "appeared", "position", "notes"]);
  assert.equal(removed["position"], record["position"]);
});

test("stat values stay free text", () => {
  const stats = { "hp": "40/40" };
  const next = withKeyValue(withKeyValue(stats, "damage", "1d6"), "item", "key");
  assert.deepEqual(next, { "hp": "40/40", "damage": "1d6", "item": "key" });

  for (const value of Object.values(next)) assert.equal(typeof value, "string");
});

test("a typed number is accepted only once it is a finite number", () => {
  for (const pending of ["", " ", "-", "+", ".", "-.", "1e", "1e-", "--1", "1.2.3", "1,000", "0x10", "Infinity", "NaN", "1e400", "十二", "12abc"]) {
    assert.equal(parseAttributeNumber(pending), null, JSON.stringify(pending));
  }

  assert.equal(parseAttributeNumber("12"), 12);
  assert.equal(parseAttributeNumber(" -3.5 "), -3.5);
  assert.equal(parseAttributeNumber("1."), 1);
  assert.equal(parseAttributeNumber(".5"), 0.5);
  assert.equal(parseAttributeNumber("1e3"), 1000);
  assert.equal(parseAttributeNumber("１２"), 12);
  assert.equal(parseAttributeNumber("1。5"), 1.5);
  assert.equal(parseAttributeNumber("－２"), -2);
  assert.ok(Object.is(parseAttributeNumber("-0"), 0));
});

test("value shapes are read from JSON types, never guessed from text", () => {
  assert.equal(attributeShape("12"), "text");
  assert.equal(attributeShape("true"), "text");
  assert.equal(attributeShape(12), "number");
  assert.equal(attributeShape(false), "boolean");
  assert.equal(attributeShape(null), "empty");
  assert.equal(attributeShape(["a"]), "list");
  assert.equal(attributeShape({ a: 1 }), "object");
  assert.equal(attributeText(true), "是");
  assert.equal(attributeText(["fire", "haunting"]), '["fire","haunting"]');
  assert.equal(attributeText(null), "null");
});
