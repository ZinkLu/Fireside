import assert from "node:assert/strict";
import test from "node:test";
import { activeSpeakerAt, eventDocId, sceneImageAt } from "./tableVisuals.ts";

const img = (ch) => ({ key: ch.repeat(64), width: 1024, height: 1024, face: "face-256-64-512" });

const seats = [
  { id: "seat_gm", role: "gm", name: "GM", entity_id: null, occupant_kind: "ai", occupant_name: "", waiting_for_player: false, on_scene: true, model_id: null },
  { id: "seat_mara", role: "player", name: "Mara", entity_id: "ent_mara", occupant_kind: "human", occupant_name: "Me", waiting_for_player: false, on_scene: true, model_id: null },
  { id: "seat_quinn", role: "player", name: "Quinn", entity_id: "ent_quinn", occupant_kind: "ai", occupant_name: "", waiting_for_player: false, on_scene: true, model_id: null },
];

const ev = (seq, kind, overrides = {}) => ({
  id: `gev_${String(seq)}`,
  game_id: "gam_1",
  seq,
  kind,
  text: "",
  author_seat_id: null,
  visibility: { kind: "scene", seat_ids: [] },
  client_key: null,
  created_at: "2026-12-01T00:00:00Z",
  ...overrides,
  detail: { roll: null, state: null, whisper_seat_id: null, knowledge_title: null, mechanics: {}, voice: "", shared: [], doc: null, ...overrides.detail },
});

test("sceneImageAt follows live scene_place and cursor-scoped scene events without leaking away scenes", () => {
  const images = { ent_hall: img("a"), ent_dock: img("b") };

  const events = [
    ev(1, "scene", { text: "Hall", detail: { doc: "ent_hall" } }),
    ev(2, "narration", { text: "Snow falls." }),
    ev(3, "scene", { text: "Dock", detail: { doc: "ent_dock" } }),
    ev(4, "scene", { text: "", detail: { doc: null } }),
  ];

  assert.deepEqual(sceneImageAt({ scene_place: "ent_hall", images }, events), images.ent_hall);
  assert.equal(sceneImageAt({ scene_place: null, images }, events), null, "Away viewer sees paper backdrop");
  assert.deepEqual(sceneImageAt({ scene_place: null, images }, events, 2), images.ent_hall);
  assert.deepEqual(sceneImageAt({ scene_place: null, images }, events, 3), images.ent_dock);
  assert.equal(sceneImageAt({ scene_place: null, images }, events, 4), null, "Cleared place falls back to paper");
});

test("activeSpeakerAt tracks speaker, clears on scene change or unillustrated speaker, and supports cursor", () => {
  const images = { ent_mara: img("c"), ent_npc: img("d") };

  const events = [
    ev(1, "speech", { author_seat_id: "seat_mara", detail: { doc: "ent_mara" } }),
    ev(2, "narration", { author_seat_id: "seat_gm" }),
    ev(3, "speech", { author_seat_id: "seat_gm", detail: { voice: "Bell Keeper", doc: "ent_npc" } }),
    ev(4, "speech", { author_seat_id: "seat_quinn", detail: { doc: "ent_quinn" } }),
    ev(5, "scene", { text: "Docks", detail: { doc: null } }),
  ];

  // After narration following Mara, Mara stays active speaker.
  assert.equal(activeSpeakerAt({ seats, images }, events, [], 2)?.name, "Mara");
  // Unseated NPC with resolved detail.doc takes active speaker.
  assert.equal(activeSpeakerAt({ seats, images }, events, [], 3)?.name, "Bell Keeper");
  // Unillustrated speaker clears portrait rather than keeping stale Bell Keeper.
  assert.equal(activeSpeakerAt({ seats, images }, events, [], 4), null);
  // New scene clears portrait.
  assert.equal(activeSpeakerAt({ seats, images }, events, [], 5), null);
  // Live speech draft takes priority in live mode.
  assert.equal(
    activeSpeakerAt({ seats, images }, events, [{ seat_id: "seat_mara", field: "speech", text: "Wait..." }])?.name,
    "Mara",
  );
});

test("eventDocId prefers detail.doc and falls back to seat entity_id", () => {
  assert.equal(eventDocId(ev(1, "speech", { author_seat_id: "seat_gm", detail: { doc: "ent_npc" } }), seats), "ent_npc");
  assert.equal(eventDocId(ev(2, "speech", { author_seat_id: "seat_mara" }), seats), "ent_mara");
  assert.equal(eventDocId(ev(3, "narration", { author_seat_id: "seat_gm" }), seats), null);
});
