import assert from "node:assert/strict";
import { test } from "node:test";
import { frameKey, frameStyle, moveFrame, parseFaceVariant, previewStyle, resizeFrame } from "./imageFrame.ts";

test("avatar names describe a square inside the original", () => {
  assert.deepEqual(parseFaceVariant("face-384-122-768"), { x: 384, y: 122, width: 768, height: 768 });
  assert.equal(parseFaceVariant("thumb"), null);
  assert.equal(parseFaceVariant("face-1-2"), null);
});

test("moving and resizing keep rectangles and squares inside the original in whole pixels", () => {
  const box = { x: 384, y: 122, width: 768, height: 768 };
  assert.deepEqual(moveFrame(box, 10.4, -20.6, 1536, 2048), { ...box, x: 394, y: 101 });
  assert.deepEqual(moveFrame(box, 5000, -5000, 1536, 2048), { ...box, x: 768, y: 0 });
  assert.deepEqual(moveFrame(box, -5000, 5000, 1536, 2048), { ...box, x: 0, y: 1280 });
  assert.deepEqual(resizeFrame(box, 100.4, 0, 1536, 2048, true), { ...box, width: 868, height: 868 });
  assert.deepEqual(resizeFrame(box, 5000, -5000, 1536, 2048, true), { ...box, width: 1152, height: 1152 });
  assert.deepEqual(resizeFrame(box, 5000, -5000, 1536, 2048, false), { ...box, width: 1152, height: 32 });
  const tiny = { x: 0, y: 0, width: 12, height: 12 };
  assert.deepEqual(resizeFrame(tiny, -5, 0, 20, 12, true), tiny);
});

test("arrow keys move and Shift resizes either dimension or the whole square", () => {
  const box = { x: 100, y: 100, width: 200, height: 200 };
  assert.deepEqual(frameKey(box, "ArrowRight", false, 1000, 800, false), { ...box, x: 116 });
  assert.deepEqual(frameKey(box, "ArrowUp", false, 1000, 800, true), { ...box, y: 84 });
  assert.deepEqual(frameKey(box, "ArrowDown", true, 1000, 800, true), { ...box, width: 216, height: 216 });
  assert.deepEqual(frameKey(box, "ArrowLeft", true, 1000, 800, false), { ...box, width: 184 });
  assert.equal(frameKey(box, "Enter", false, 1000, 800, true), null);
});

test("the preview uses the selected rectangle's aspect and origin", () => {
  const box = { x: 250, y: 100, width: 500, height: 400 };
  assert.deepEqual(frameStyle(box, 1000, 2000), { left: "25%", top: "5%", width: "50%", height: "20%" });
  assert.deepEqual(previewStyle(box, 1000), { width: "200%", left: "-50%", top: "-25%" });
});
