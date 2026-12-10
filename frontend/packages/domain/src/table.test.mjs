import assert from "node:assert/strict";
import { test } from "node:test";
import { chooseOccupant, continuesAuthor, defaultSeatChoices, humanOccupantLabel, isPrivateEvent, mergeEvents, ownerDisplayNameOf, presentSeatCount, revealsFor, seatInitial, seatNameOf, seatPlans, silenceCueOf, speakerOf, stateAudienceHint, stateOwnerOf } from "./table.ts";

const event = (seq, extra = {}) => ({ id: `evt_${String(seq)}`, seq, kind: "speech", text: String(seq), detail: { voice: "" }, ...extra });

test("players and an observing owner count only members present in their shared scene", () => {
  const gm = { id: "sea_gm", role: "gm", on_scene: true };
  const players = ["白小楼", "柳残阳", "苏晚晴"].map((name, index) => ({ id: `sea_player_${index}`, name, role: "player", on_scene: true }));
  const awayNpcs = ["燕十三", "金不换", "哑仆", "霜夫人"].map((name, index) => ({ id: `sea_npc_${index}`, name, role: "npc", on_scene: false }));
  const ownerSeats = [gm, ...players, ...awayNpcs];
  const playerSeats = [gm, ...players];

  assert.equal(ownerSeats.length, 8);
  assert.equal(awayNpcs.length, 4);
  assert.equal(presentSeatCount(ownerSeats), 4);
  assert.equal(presentSeatCount(playerSeats), 4);
  assert.equal(presentSeatCount([...ownerSeats, { id: "sea_other", role: "player", on_scene: false }]), 4);
});

test("merging keeps one event per sequence number, in order, whatever order frames arrive in", () => {
  const merged = mergeEvents([event(1), event(3)], [event(2), event(3, { text: "latest" }), event(4)]);
  assert.deepEqual(merged.map(({ seq }) => seq), [1, 2, 3, 4]);
  assert.equal(merged[2].text, "latest");
});

test("whispers and private clues stay out of the public narrative while public clues join it", () => {
  const seats = { kind: "seats", seat_ids: ["gm", "p1"] };
  const scene = { kind: "scene", seat_ids: ["gm", "p1", "p2"] };

  for (const kind of ["whisper", "reveal"]) assert.equal(isPrivateEvent({ kind, visibility: seats }), true);
  assert.equal(isPrivateEvent({ kind: "reveal", visibility: scene }), false);

  for (const kind of ["narration", "speech", "action", "roll", "state", "scene", "system"]) {
    assert.equal(isPrivateEvent({ kind, visibility: scene }), false);
  }
});

test("a seat holds the clues addressed to it and the public clues given while it was present", () => {
  const clue = (seq, visibility, shared = []) => event(seq, { kind: "reveal", visibility, detail: { shared } });

  const events = [
    clue(4, { kind: "scene", seat_ids: ["gm", "p1"] }),
    clue(2, { kind: "seats", seat_ids: ["gm", "p1"] }, ["p1"]),
    clue(3, { kind: "seats", seat_ids: ["gm", "p2"] }, ["p2"]),
    clue(5, { kind: "scene", seat_ids: ["gm", "p2"] }),
    event(6, { kind: "narration", visibility: { kind: "scene", seat_ids: ["gm", "p1"] } }),
  ];

  assert.deepEqual(revealsFor(events, "p1").map(({ seq }) => seq), [2, 4]);
  assert.deepEqual(revealsFor(events, "p2").map(({ seq }) => seq), [3, 5]);
});

test("an NPC who has not appeared reads as someone rather than an internal identity", () => {
  assert.equal(seatNameOf([{ id: "sea_1", name: "Morgan" }], "sea_1"), "Morgan");
  assert.equal(seatNameOf([], "sea_2"), "有人");
  assert.equal(seatNameOf([], null), "有人");
  assert.equal(seatInitial(" 🛶Quinn"), "🛶");
});

test("ownerDisplayNameOf and humanOccupantLabel provide localized fallbacks while preserving explicit names", () => {
  assert.equal(ownerDisplayNameOf(""), "我");
  assert.equal(ownerDisplayNameOf("   "), "我");
  assert.equal(ownerDisplayNameOf(null), "我");
  assert.equal(ownerDisplayNameOf("老周"), "老周");
  assert.equal(ownerDisplayNameOf("Owner"), "Owner");
  assert.equal(ownerDisplayNameOf("Me"), "Me");

  assert.equal(humanOccupantLabel("", true), "房主");
  assert.equal(humanOccupantLabel("   ", true), "房主");
  assert.equal(humanOccupantLabel("", false), "朋友");
  assert.equal(humanOccupantLabel("老周", true), "老周");
  assert.equal(humanOccupantLabel("小明", false), "小明");
  assert.equal(humanOccupantLabel("Owner", true), "Owner");
  assert.equal(humanOccupantLabel("Me", true), "Me");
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

test("a runtime change names its document before the seat holding it, and shared state names no one", () => {
  // An unseated NPC, monster, item or place carries only its document name.
  assert.equal(stateOwnerOf({ doc_name: "守门石像", seat_name: "" }), "守门石像");
  // Older events and rows serialized without an empty document name still name the seat.
  assert.equal(stateOwnerOf({ seat_name: "方小满" }), "方小满");
  assert.equal(stateOwnerOf({ doc_name: "方小满的人物卡", seat_name: "方小满" }), "方小满的人物卡");
  assert.equal(stateOwnerOf({ doc_name: "", seat_name: "" }), undefined);
});

test("the GM side sees who else can read each private state change", () => {
  const seats = [
    { id: "gm", name: "GM", role: "gm" },
    { id: "p1", name: "方小满", role: "player" },
    { id: "p2", name: "冯二娘", role: "player" },
  ];

  const change = (visibility, state = { key: "体力", seat_name: "" }) => ({ visibility, detail: { state } });

  // State on an unseated document stays with the GM.
  assert.equal(stateAudienceHint(change({ kind: "gm_only", seat_ids: ["gm"] }, { key: "裂痕", doc_name: "守门石像", seat_name: "" }), seats), "仅 GM 可见");
  assert.equal(stateAudienceHint(change({ kind: "seats", seat_ids: ["gm", "p1"] }, { key: "体力", seat_name: "方小满" }), seats), "仅 方小满 与 GM 可见");
  assert.equal(stateAudienceHint(change({ kind: "seats", seat_ids: ["gm", "p1", "p2"] }), seats), "仅 方小满、冯二娘 与 GM 可见");
  assert.equal(stateAudienceHint(change({ kind: "seats", seat_ids: ["gm"] }), seats), "仅 GM 可见");
  // Shared state in the scene is public and carries no hint.
  assert.equal(stateAudienceHint(change({ kind: "scene", seat_ids: ["gm", "p1", "p2"] }), seats), undefined);
});

test("a character's silence on its turn reads as a stage cue under its seat name, and no other system line does", () => {
  const seats = [{ id: "sea_1", name: "方小满" }];
  const silence = (extra = {}) => event(5, { kind: "system", author_seat_id: "sea_1", detail: { voice: "", mechanics: { silence: true } }, ...extra });

  assert.equal(silenceCueOf(seats, silence()), "方小满沉默不语。");
  assert.equal(silenceCueOf([], silence()), "有人沉默不语。");
  assert.equal(silenceCueOf(seats, silence({ kind: "action" })), undefined);
  assert.equal(silenceCueOf(seats, silence({ detail: { voice: "", mechanics: { screen_roll: true } } })), undefined);
  assert.equal(silenceCueOf(seats, silence({ detail: { voice: "" } })), undefined);
});
