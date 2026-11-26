import assert from "node:assert/strict";
import { test } from "node:test";
import { chooseOccupant, continuesAuthor, defaultSeatChoices, isPrivateEvent, mergeEvents, presentSeatCount, seatInitial, seatNameOf, seatPlans, speakerOf } from "./table.ts";

const event = (seq, extra = {}) => ({ id: `evt_${String(seq)}`, seq, kind: "speech", text: String(seq), detail: { voice: "" }, ...extra });

test("players and an observing owner count only members present in their shared scene", () => {
  const gm = { id: "sea_gm", role: "gm", scene_group: "main" };
  const players = ["白小楼", "柳残阳", "苏晚晴"].map((name, index) => ({ id: `sea_player_${index}`, name, role: "player", scene_group: "main" }));
  const awayNpcs = ["燕十三", "金不换", "哑仆", "霜夫人"].map((name, index) => ({ id: `sea_npc_${index}`, name, role: "npc", scene_group: null }));
  const ownerSeats = [gm, ...players, ...awayNpcs];
  const playerSeats = [gm, ...players];

  assert.equal(ownerSeats.length, 8);
  assert.equal(awayNpcs.length, 4);
  assert.equal(presentSeatCount(ownerSeats, "main"), 4);
  assert.equal(presentSeatCount(playerSeats, "main"), 4);
  assert.equal(presentSeatCount([...ownerSeats, { id: "sea_other", role: "player", scene_group: "tower" }], "main"), 4);
});

test("merging keeps one event per sequence number, in order, whatever order frames arrive in", () => {
  const merged = mergeEvents([event(1), event(3)], [event(2), event(3, { text: "latest" }), event(4)]);
  assert.deepEqual(merged.map(({ seq }) => seq), [1, 2, 3, 4]);
  assert.equal(merged[2].text, "latest");
});

test("whispers and reveals stay out of the public narrative", () => {
  for (const kind of ["whisper", "reveal"]) assert.equal(isPrivateEvent({ kind }), true);

  for (const kind of ["narration", "speech", "action", "roll", "state", "scene", "system"]) assert.equal(isPrivateEvent({ kind }), false);
});

test("an NPC who has not appeared reads as someone rather than an internal identity", () => {
  assert.equal(seatNameOf([{ id: "sea_1", name: "Morgan" }], "sea_1"), "Morgan");
  assert.equal(seatNameOf([], "sea_2"), "有人");
  assert.equal(seatNameOf([], null), "有人");
  assert.equal(seatInitial(" 🛶Quinn"), "🛶");
});

test("consecutive lines from one author read as one block, narration always stands alone", () => {
  const a = event(1, { author_seat_id: "sea_1" });
  assert.equal(continuesAuthor(undefined, a), false);
  assert.equal(continuesAuthor(a, event(2, { author_seat_id: "sea_1", kind: "action" })), true);
  assert.equal(continuesAuthor(a, event(2, { author_seat_id: "sea_2" })), false);
  assert.equal(continuesAuthor(a, event(2, { author_seat_id: "sea_1", kind: "narration" })), false);
});

test("an extra played by the GM speaks under its own name, and two extras are two speakers", () => {
  const seats = [{ id: "sea_gm", name: "GM" }];
  const clerk = event(1, { author_seat_id: "sea_gm", detail: { voice: "Clerk" } });
  const guard = event(2, { author_seat_id: "sea_gm", detail: { voice: "Guard" } });
  assert.equal(speakerOf(seats, clerk), "Clerk");
  assert.equal(speakerOf(seats, event(3, { author_seat_id: "sea_gm" })), "GM");
  assert.equal(continuesAuthor(clerk, guard), false);
  assert.equal(continuesAuthor(clerk, event(3, { author_seat_id: "sea_gm", kind: "action", detail: { voice: "Clerk" } })), true);
  assert.equal(continuesAuthor(clerk, event(3, { author_seat_id: "sea_gm", kind: "ooc", detail: { voice: "Clerk" } })), false);
});

test("by default AI runs the game and I take the first player seat", () => {
  const seats = [{ entity_id: "ent_npc", role: "npc" }, { entity_id: "ent_a", role: "player" }, { entity_id: "ent_b", role: "player" }];
  assert.deepEqual(defaultSeatChoices(seats), [
    { entity_id: null, occupant: "ai" }, { entity_id: "ent_npc", occupant: "ai" }, { entity_id: "ent_a", occupant: "me" }, { entity_id: "ent_b", occupant: "ai" },
  ]);
  assert.equal(defaultSeatChoices([{ entity_id: "ent_npc", role: "npc" }])[0].occupant, "me");
});

test("taking a seat frees the one I held; other choices stay", () => {
  const choices = [{ entity_id: null, occupant: "ai" }, { entity_id: "ent_a", occupant: "me" }, { entity_id: "ent_b", occupant: "open" }];
  const next = chooseOccupant(choices, null, "me");
  assert.deepEqual(next.map(({ occupant }) => occupant), ["me", "ai", "open"]);
  assert.deepEqual(chooseOccupant(next, "ent_b", "ai").map(({ occupant }) => occupant), ["me", "ai", "ai"]);
  assert.deepEqual(seatPlans(next)[0], { entity_id: null, occupant: "me" });
});
