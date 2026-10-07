import assert from "node:assert/strict";
import { test } from "node:test";
import { ownsRestoredSeat } from "./seatAccess.ts";
test("restoring a seat requires the same human identity, not merely a human occupant", () => {
  assert.equal(ownsRestoredSeat([{ id: "seat", occupant: { kind: "human", principal_id: "owner" } }], "seat", "owner"), true);
  for (const occupant of [{ kind: "human", principal_id: "other" }, { kind: "agent" }, { kind: "vacant" }]) assert.equal(ownsRestoredSeat([{ id: "seat", occupant }], "seat", "owner"), false);
  assert.equal(ownsRestoredSeat([], "seat", "owner"), false);
});
