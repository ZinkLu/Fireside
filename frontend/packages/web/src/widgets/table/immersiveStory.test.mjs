import assert from "node:assert/strict";
import test from "node:test";
import { immersiveFocus, isFocus, offStage, staysOnStage } from "./immersiveStory.ts";

const event = (seq, kind = "speech") => ({ id: `event_${seq}`, seq, kind });
const beat = (raw, part = 0) => ({ beatId: `${raw.id}:${part}`, event: { raw } });

test("immersive focus uses the last historical story and keeps trailing state at the shared cursor", () => {
  const narration = event(1, "narration");
  const result = immersiveFocus([narration, event(2, "state"), event(3, "system")], []);
  assert.equal(result.event, narration);
  assert.equal(result.cursorSeq, 3);
  assert.equal(result.beatId, undefined);
});

test("released paragraph determines focus without advancing or modifying playback", () => {
  const history = [event(1, "scene")];
  const speech = event(2);
  const released = [beat(speech, 0), beat(speech, 1)];
  const before = structuredClone(released);
  const focused = immersiveFocus(history, released);
  assert.equal(focused.event, speech);
  assert.equal(focused.beatId, "event_2:1");
  assert.equal(focused.cursorSeq, 2);
  assert.deepEqual(released, before);
});

test("scene transitions clear the previous dialogue and empty projections stay empty", () => {
  const scene = event(4, "scene");
  assert.equal(immersiveFocus([event(1)], [beat(scene)]).event, scene);
  assert.deepEqual(immersiveFocus([], []), { event: undefined, beatId: undefined, cursorSeq: 0, momentSeq: 0 });
});

test("a public clue the GM laid before narrating stays on stage with that narration", () => {
  // The GM gives the clue during its turn; the narration commits after it.
  const speech = event(10);
  const clue = event(11, "reveal");
  const narration = event(12, "narration");
  const fromHistory = immersiveFocus([speech, clue, narration], []);

  assert.equal(fromHistory.event, narration);
  assert.equal(fromHistory.momentSeq, 10);
  assert.equal(offStage(fromHistory, clue), false);
  assert.equal(offStage(fromHistory, speech), true);
  assert.equal(offStage(fromHistory, narration), false);

  // Live playback releases the clue together with the first paragraph and keeps it through the last.
  for (const part of [0, 1]) {
    const live = immersiveFocus([speech], [beat(clue), ...Array.from({ length: part + 1 }, (_, index) => beat(narration, index))]);

    assert.equal(live.beatId, `event_12:${part}`);
    assert.equal(offStage(live, clue, beat(clue).beatId), false);
    assert.equal(offStage(live, narration, `event_12:${part}`), false);

    // Earlier paragraphs of the focused narration leave the stage; the clue does not.
    if (part > 0) assert.equal(offStage(live, narration, "event_12:0"), true);
  }
});

test("only the focused beat leads the immersive view, ahead of the clues of its moment", () => {
  const speech = event(10);
  const clue = event(11, "reveal");
  const narration = event(12, "narration");
  const fromHistory = immersiveFocus([speech, clue, narration], []);

  assert.equal(isFocus(fromHistory, narration), true);
  assert.equal(isFocus(fromHistory, clue), false);

  const live = immersiveFocus([speech], [beat(clue), beat(narration, 0), beat(narration, 1)]);

  assert.equal(isFocus(live, narration, "event_12:1"), true);
  assert.equal(isFocus(live, narration, "event_12:0"), false);
  assert.equal(isFocus(live, clue, beat(clue).beatId), false);
  // While a released beat holds the focus, no historical line does.
  assert.equal(isFocus(live, speech), false);
});

test("a roll inside the GM's turn keeps the clue in the same moment", () => {
  const clue = event(11, "reveal");
  const focus = immersiveFocus([event(10), clue, event(12, "roll"), event(13, "narration")], []);

  assert.equal(focus.momentSeq, 10);
  assert.equal(staysOnStage(focus, clue), true);
});

test("the next line or a scene change takes earlier clues off the stage", () => {
  const clue = event(11, "reveal");
  const answered = immersiveFocus([event(10), clue, event(12, "narration")], [beat(event(13))]);

  assert.equal(answered.momentSeq, 12);
  assert.equal(staysOnStage(answered, clue), false);

  const moved = immersiveFocus([event(10), clue, event(12, "scene"), event(13, "narration")], []);

  assert.equal(staysOnStage(moved, clue), false);
  // Only clues stay; other cues from the moment leave the stage as before.
  assert.equal(staysOnStage(immersiveFocus([event(10), event(11, "state"), event(12, "narration")], []), event(11, "state")), false);
});

test("a clue laid after the last line, or before any line, stays visible", () => {
  const late = event(3, "reveal");
  const focus = immersiveFocus([event(1, "narration"), event(2), late], []);

  assert.equal(offStage(focus, late), false);

  const opening = event(1, "reveal");
  const first = immersiveFocus([opening, event(2, "narration")], []);

  assert.equal(first.momentSeq, 0);
  assert.equal(offStage(first, opening), false);
});
