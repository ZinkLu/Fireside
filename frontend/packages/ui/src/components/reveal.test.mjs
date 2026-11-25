import assert from "node:assert/strict";
import { test } from "node:test";
import { advanceReveal, DEFAULT_PACE, revealCut } from "./reveal.ts";

const run = (shown, target, ms, step = 16) => {
  let at = shown;

  for (let t = 0; t < ms; t += step) at = advanceReveal(at, target, step);

  return at;
};

test("a big chunk unrolls over about the catch-up time instead of appearing at once", () => {
  assert.ok(advanceReveal(0, 300, 16) < 10, "one frame shows only a few characters");
  assert.ok(run(0, 300, 200) < 300, "still unrolling after 200ms");
  assert.equal(run(0, 300, DEFAULT_PACE.catchUpMs * 4), 300, "caught up well within a few catch-up periods");
});

test("small backlogs move at the minimum pace and never overshoot", () => {
  const after = advanceReveal(0, 2, 16);
  assert.ok(after > 0 && after <= 2);
  assert.equal(run(0, 2, 1000), 2);
});

test("regular four-character chunks keep the visible line within two chunks of the stream", () => {
  let position = 0;

  for (let received = 4; received <= 112; received += 4) {
    for (let frame = 0; frame < 4; frame++) position = advanceReveal(position, received, 15);
    assert.ok(received - Math.floor(position) <= 8);
  }
});

test("a shrinking text (retry) snaps back and a hidden tab does not jump to the end", () => {
  assert.equal(advanceReveal(40, 12, 16), 12);
  assert.ok(advanceReveal(0, 500, 60_000) < 500, "one long frame is clamped");
});

test("the cut never splits a surrogate pair", () => {
  const text = "A😀B";
  assert.equal(revealCut(text, 2), 3);
  assert.equal(revealCut(text, 1.9), 1);
  assert.equal(revealCut(text, 99), text.length);
});
