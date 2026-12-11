import assert from "node:assert/strict";
import test from "node:test";
import { persistence, storageKeys } from "./persistence.ts";

test("a typed preference reads old keys, validates corrupt data and clears both spellings", t => {
  const values = new Map([["fireside:reading-prefs", '{"size":2}']]);
  const original = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  Object.defineProperty(globalThis, "localStorage", { configurable: true, value: {
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
    removeItem: key => values.delete(key),
  } });
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "localStorage", original);
    else delete globalThis.localStorage;
  });
  const slot = persistence.local.json(storageKeys.reading, value => value?.size ?? 1);
  assert.equal(slot.read(), 2);
  const preferences = persistence.local.json(storageKeys.reading, value => value ?? { size: 1 });
  preferences.write({ size: 3 });
  assert.equal(slot.read(), 3);
  values.set(storageKeys.reading, "{");
  assert.equal(slot.read(), 1);
  slot.remove();
  assert.equal(values.size, 0);
});
