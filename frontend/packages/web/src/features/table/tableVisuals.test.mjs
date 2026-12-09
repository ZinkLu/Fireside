import assert from "node:assert/strict";
import test from "node:test";
import { activeBodyImageSelector, activeSpeakerAt, clueImageAlt, clueImageOf, documentImageChoices, draftDocId, eventDocId, sceneImageAt } from "./tableVisuals.ts";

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
  const images = { ent_hall: img("a"), ent_dock: img("b"), med_snow: img("s"), med_brawl: img("r") };

  const events = [
    ev(1, "scene", { text: "Hall", detail: { doc: "ent_hall" } }),
    ev(2, "narration", { text: "Snow falls." }),
    ev(3, "scene", { text: "Hall", detail: { doc: "ent_hall", image: "med_snow" } }),
    ev(4, "scene", { text: "Dock", detail: { doc: "ent_dock" } }),
    ev(5, "scene", { text: "", detail: { doc: null } }),
  ];

  assert.deepEqual(sceneImageAt({ scene_place: "ent_hall", scene_image: null, images }, events), images.ent_hall);
  assert.deepEqual(sceneImageAt({ scene_place: "ent_hall", scene_image: "med_brawl", images }, events), images.med_brawl);
  assert.equal(sceneImageAt({ scene_place: null, scene_image: null, images }, events), null, "Away viewer sees paper backdrop");
  assert.deepEqual(sceneImageAt({ scene_place: null, scene_image: null, images }, events, 2), images.ent_hall);
  assert.deepEqual(sceneImageAt({ scene_place: null, scene_image: null, images }, events, 3), images.med_snow);
  assert.deepEqual(sceneImageAt({ scene_place: null, scene_image: null, images }, events, 4), images.ent_dock);
  assert.equal(sceneImageAt({ scene_place: null, scene_image: null, images }, events, 5), null, "Cleared place falls back to paper");
});

test("documentImageChoices and activeBodyImageSelector expose 1-based selectors instead of raw asset IDs", () => {
  const entry = {
    has_avatar: true,
    body_markdown: "Hall.\n\n![雪夜酒馆](asset:med_snow)\n\n![](asset:med_plain)\n",
  };

  assert.deepEqual(documentImageChoices(entry), [
    { value: "", label: "文档主图（默认）", assetId: null },
    { value: "1", label: "#1 雪夜酒馆", assetId: "med_snow" },
    { value: "2", label: "#2 正文附图", assetId: "med_plain" },
  ]);
  assert.equal(activeBodyImageSelector(entry, "med_snow"), "1");
  assert.equal(activeBodyImageSelector(entry, "med_plain"), "2");
  assert.equal(activeBodyImageSelector(entry, "med_other"), "");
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
  assert.equal(
    activeSpeakerAt({ seats, images }, events.slice(0, 3), [{ seat_id: "seat_quinn", field: "speech", text: "Wait..." }]),
    null,
    "An unillustrated live speaker clears the previous speaker's portrait",
  );
});

test("a figure the GM voices takes the stage while its line streams, under its own name and portrait", () => {
  const images = { ent_mara: img("c"), ent_npc: img("d") };
  const events = [ev(1, "speech", { author_seat_id: "seat_mara", detail: { doc: "ent_mara" } })];
  const keeper = { seat_id: "seat_gm", field: "speech", text: "Halt.", voice: "Old Lantern", doc: "ent_npc" };

  assert.deepEqual(activeSpeakerAt({ seats, images }, events, [keeper]), {
    docId: "ent_npc",
    name: "Old Lantern",
    image: images.ent_npc,
    color: undefined,
  });
  // An improvised figure has no portrait, so the previous speaker's does not linger behind its line.
  assert.equal(activeSpeakerAt({ seats, images }, events, [{ ...keeper, voice: "a gull", doc: null }]), null);
  // The GM's own narration draft leaves the stage to the last speaker.
  assert.equal(activeSpeakerAt({ seats, images }, events, [{ seat_id: "seat_gm", field: "narration", text: "Fog." }])?.name, "Mara");
});

test("draftDocId reads a voiced figure's document and otherwise the drafting seat's character", () => {
  assert.equal(draftDocId({ seat_id: "seat_gm", voice: "Old Lantern", doc: "ent_npc" }, seats), "ent_npc");
  assert.equal(draftDocId({ seat_id: "seat_gm", voice: "a gull", doc: null }, seats), null);
  assert.equal(draftDocId({ seat_id: "seat_gm", voice: "a gull" }, seats), null);
  assert.equal(draftDocId({ seat_id: "seat_quinn" }, seats), "ent_quinn");
  assert.equal(draftDocId({ seat_id: "seat_gm" }, seats), null);
});

test("eventDocId prefers detail.doc and falls back to seat entity_id", () => {
  assert.equal(eventDocId(ev(1, "speech", { author_seat_id: "seat_gm", detail: { doc: "ent_npc" } }), seats), "ent_npc");
  assert.equal(eventDocId(ev(2, "speech", { author_seat_id: "seat_mara" }), seats), "ent_mara");
  assert.equal(eventDocId(ev(3, "narration", { author_seat_id: "seat_gm" }), seats), null);
});

test("a clue shows the image picked from its document, else the document's art, on every surface", () => {
  const images = { ent_letter: img("l"), med_seal: img("m") };

  assert.deepEqual(clueImageOf(images, { doc: "ent_letter", image: "med_seal" }), images.med_seal);
  assert.deepEqual(clueImageOf(images, { doc: "ent_letter", image: null }), images.ent_letter);
  // An image the viewer cannot load falls back to the document's art; without either there is none.
  assert.deepEqual(clueImageOf(images, { doc: "ent_letter", image: "med_hidden" }), images.ent_letter);
  assert.equal(clueImageOf(images, { doc: "ent_plain" }), null);
  assert.equal(clueImageOf(undefined, { doc: "ent_letter", image: "med_seal" }), null);
  assert.equal(clueImageAlt({ knowledge_title: " 火漆密信 " }), "火漆密信");
  assert.equal(clueImageAlt({ knowledge_title: null }), "线索附图");
});
