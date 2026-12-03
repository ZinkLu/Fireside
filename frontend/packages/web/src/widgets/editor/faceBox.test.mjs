import assert from "node:assert/strict";
import { test } from "node:test";
import { faceBoxFrame, faceBoxKey, faceBoxPreview, minFaceSide, moveFaceBox, parseFaceVariant, resizeFaceBox } from "./faceBox.ts";

test("face variant names carry the box", () => {
  assert.deepEqual(parseFaceVariant("face-384-122-768"), { x: 384, y: 122, s: 768 });
  assert.equal(parseFaceVariant("thumb"), null);
  assert.equal(parseFaceVariant("face-1-2"), null);
});

test("moving keeps the size and stays inside the image in whole pixels", () => {
  const box = { x: 384, y: 122, s: 768 };
  assert.deepEqual(moveFaceBox(box, 10.4, -20.6, 1536, 2048), { x: 394, y: 101, s: 768 });
  assert.deepEqual(moveFaceBox(box, 5000, -5000, 1536, 2048), { x: 768, y: 0, s: 768 });
  assert.deepEqual(moveFaceBox(box, -5000, 5000, 1536, 2048), { x: 0, y: 1280, s: 768 });
});

test("resizing keeps the top-left corner and the box inside the image", () => {
  const box = { x: 384, y: 122, s: 768 };
  assert.deepEqual(resizeFaceBox(box, 100.4, 1536, 2048), { x: 384, y: 122, s: 868 });
  assert.deepEqual(resizeFaceBox(box, 5000, 1536, 2048), { x: 384, y: 122, s: 1152 });
  assert.deepEqual(resizeFaceBox(box, -5000, 1536, 2048), { x: 384, y: 122, s: 32 });
  assert.equal(minFaceSide(20, 12), 12);
  assert.deepEqual(resizeFaceBox({ x: 0, y: 0, s: 12 }, -5, 20, 12), { x: 0, y: 0, s: 12 });
});

test("arrow keys move the box and Shift resizes it", () => {
  const box = { x: 100, y: 100, s: 200 };
  assert.deepEqual(faceBoxKey(box, "ArrowRight", false, 1000, 800), { x: 116, y: 100, s: 200 });
  assert.deepEqual(faceBoxKey(box, "ArrowUp", false, 1000, 800), { x: 100, y: 84, s: 200 });
  assert.deepEqual(faceBoxKey(box, "ArrowDown", true, 1000, 800), { x: 100, y: 100, s: 216 });
  assert.deepEqual(faceBoxKey(box, "ArrowLeft", true, 1000, 800), { x: 100, y: 100, s: 184 });
  assert.equal(faceBoxKey(box, "Enter", false, 1000, 800), null);
});

test("the frame and the preview follow the box", () => {
  const box = { x: 250, y: 100, s: 500 };
  assert.deepEqual(faceBoxFrame(box, 1000, 2000), { left: "25%", top: "5%", width: "50%", height: "25%" });
  assert.deepEqual(faceBoxPreview(box, 1000), { width: "200%", left: "-50%", top: "-20%" });
});
