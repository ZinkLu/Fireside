import assert from "node:assert/strict";
import test from "node:test";
import { immersiveFocus } from "./immersiveStory.ts";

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
  assert.deepEqual(immersiveFocus([], []), { event: undefined, beatId: undefined, cursorSeq: 0 });
});
