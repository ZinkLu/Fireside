import assert from "node:assert/strict";
import test from "node:test";
import { liveDraftsReducer, NO_LIVE_DRAFTS } from "./liveDrafts.ts";

const draft = (seatId, field, text) => ({ type: "draft", draft: { seat_id: seatId, field, text } });
const event = (seatId, kind, text) => ({ type: "event", event: { author_seat_id: seatId, kind, text } });
const working = (busy, seatId = null) => ({ type: "working", working: { busy, seat_id: seatId } });
const progress = (seatId, shown) => ({ type: "progress", seatId, shown });
const run = (...actions) => actions.reduce(liveDraftsReducer, NO_LIVE_DRAFTS);

test("a draft line shows only the first reading beat and keeps its reveal while it grows", () => {
  const first = run(draft("gm", "narration", "The passage"), progress("gm", 6));
  const grown = liveDraftsReducer(first, draft("gm", "narration", "The passage opens ahead.\n\nCold air"));

  assert.deepEqual(grown.drafts.gm, { seat_id: "gm", field: "narration", text: "The passage opens ahead.", part: 1 });
  assert.equal(grown.shown.gm, 6);
  // An unchanged line is the same state.
  assert.equal(liveDraftsReducer(grown, draft("gm", "narration", "The passage opens ahead.")), grown);
});

test("a new reply part restarts the line and forgets what the reader saw of the old one", () => {
  const before = run(draft("ai1", "speech", "Let me think"), progress("ai1", 5));

  for (const next of [draft("ai1", "action", "Let me think about it"), draft("ai1", "speech", "Who is there?")]) {
    const after = liveDraftsReducer(before, next);
    assert.equal(after.drafts.ai1.part, 2);
    assert.equal(after.shown.ai1, undefined);
  }

  // An empty draft removes the line.
  assert.deepEqual(liveDraftsReducer(before, draft("ai1", "speech", " ")).drafts, {});
});

test("the committed event takes over the line it continues and keeps the reader's place for the hand-off", () => {
  const drafted = run(draft("ai1", "action", "Lifts the lamp"), progress("ai1", 9));
  const taken = liveDraftsReducer(drafted, event("ai1", "action", "Lifts the lamp.\n\nSteps in."));

  assert.deepEqual(taken.drafts, {});
  assert.equal(taken.shown.ai1, 9);
  // The seat's later events of the same turn leave the hand-off alone.
  assert.equal(liveDraftsReducer(taken, event("ai1", "speech", "Who is there?")), taken);
  assert.deepEqual(liveDraftsReducer(taken, { type: "consume", seatId: "ai1" }).shown, {});
});

test("an event that does not continue the draft never resumes from it", () => {
  const drafted = run(draft("gm", "narration", "The bell tolls once"), progress("gm", 12));

  for (const other of [event("gm", "speech", "The bell tolls once."), event("gm", "narration", "The door opens.")]) {
    const after = liveDraftsReducer(drafted, other);
    assert.deepEqual([after.drafts, after.shown], [{}, {}]);
  }
});

test("a GM beat that narrated around its tool calls hands its first block's draft to the one narration of the beat", () => {
  // The draft is the first reading beat of the beat's first narration block; the committed narration joins every
  // block the GM wrote before, between and after its tool calls, a blank line apart, so it starts with that beat.
  const first = "The lamps gutter as the tide turns.";
  const drafted = run(draft("gm", "narration", "The lamps"), progress("gm", 5), draft("gm", "narration", `${first}\n\nSalt`));
  assert.deepEqual([drafted.drafts.gm.text, drafted.drafts.gm.part, drafted.shown.gm], [first, 1, 5]);

  const taken = liveDraftsReducer(drafted, event("gm", "narration", `${first}\n\nSalt crusts the rail.\n\nA gull cries over the water.`));
  assert.deepEqual([taken.drafts, taken.shown.gm], [{}, 5]);
});

test("an AI seat's later blocks of the same turn never take over or reset the hand-off of its first", () => {
  const drafted = run(draft("ai1", "action", "Mara glances at the bell tower."), progress("ai1", 10));
  const taken = liveDraftsReducer(drafted, event("ai1", "action", "Mara glances at the bell tower."));

  for (const later of [event("ai1", "action", "Mara lifts the lantern."), event("ai1", "speech", "Over there.")]) {
    assert.equal(liveDraftsReducer(taken, later), taken);
  }

  assert.equal(taken.shown.ai1, 10);
});

test("a draft that ends without its event is dropped with the reader's progress", () => {
  const drafted = run(draft("ai1", "speech", "Perhaps"), progress("ai1", 4), draft("gm", "narration", "Rain"));

  // Another seat at work means this seat passed or failed; the working seat keeps its line.
  const passed = liveDraftsReducer(drafted, working(true, "gm"));
  assert.deepEqual(Object.keys(passed.drafts), ["gm"]);
  assert.deepEqual(passed.shown, {});
  assert.deepEqual(liveDraftsReducer(passed, working(false)).drafts, {});
  // Progress for a seat without a line is ignored.
  assert.equal(liveDraftsReducer(passed, progress("ai1", 7)), passed);
  assert.deepEqual(liveDraftsReducer(drafted, { type: "reset" }), NO_LIVE_DRAFTS);
});

const voiced = (voice, field, text, doc = null) => ({ type: "draft", draft: { seat_id: "gm", field, text, voice, doc } });
const spoken = (voice, kind, text) => ({ type: "event", event: { author_seat_id: "gm", kind, text, detail: { voice } } });

test("a figure the GM voices keeps its name and portrait on the GM's line and hands off to its own event", () => {
  const drafted = run(draft("gm", "narration", "Fog rolls in."), event("gm", "narration", "Fog rolls in."), voiced("the ferryman", "speech", "Hold"), progress("gm", 4));

  assert.deepEqual(drafted.drafts.gm, { seat_id: "gm", field: "speech", text: "Hold", part: 2, voice: "the ferryman", doc: null });
  const grown = liveDraftsReducer(drafted, voiced("the ferryman", "speech", "Hold the rope.\n\nNo, the other one."));
  assert.deepEqual([grown.drafts.gm.text, grown.drafts.gm.part, grown.shown.gm], ["Hold the rope.", 2, 4]);
  // Its committed line, under the same figure, takes over at the reader's place.
  const taken = liveDraftsReducer(grown, spoken("the ferryman", "speech", "Hold the rope.\n\nNo, the other one."));
  assert.deepEqual([taken.drafts, taken.shown.gm], [{}, 4]);
});

test("another figure, or the GM's own line, never continues or resumes a voiced draft", () => {
  const drafted = run(voiced("Old Lantern", "speech", "Who rang", "ent_keeper"), progress("gm", 3));

  const other = liveDraftsReducer(drafted, voiced("the ferryman", "speech", "Who rang the bell?"));
  assert.deepEqual([other.drafts.gm.part, other.drafts.gm.voice, other.drafts.gm.doc, other.shown.gm], [2, "the ferryman", null, undefined]);
  // The same text under another figure is a new line, not an unchanged one.
  assert.notEqual(liveDraftsReducer(drafted, voiced("the ferryman", "speech", "Who rang")), drafted);

  for (const committed of [spoken("the ferryman", "speech", "Who rang the bell?"), event("gm", "speech", "Who rang the bell?")]) {
    const after = liveDraftsReducer(drafted, committed);
    assert.deepEqual([after.drafts, after.shown], [{}, {}]);
  }
});
