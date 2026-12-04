import assert from "node:assert/strict";
import { test } from "node:test";
import {
  clampWingWidth,
  resolveTableWidths,
  TABLE_BREAKPOINTS,
  TABLE_WING_LIMITS,
} from "./tableWings.ts";

test("clampWingWidth enforces min, max, and container main-column budget", () => {
  assert.equal(clampWingWidth("left", 100), TABLE_WING_LIMITS.left.min);
  assert.equal(clampWingWidth("left", 999), TABLE_WING_LIMITS.left.max);
  assert.equal(clampWingWidth("right", 100), TABLE_WING_LIMITS.right.min);
  assert.equal(clampWingWidth("right", 999), TABLE_WING_LIMITS.right.max);

  assert.equal(clampWingWidth("left", 420, 1120, 320), 340);
  assert.equal(clampWingWidth("left", 300, 800, 320), TABLE_WING_LIMITS.left.min);
});

test("resolveTableWidths preserves compressed preferences and scales oversized pairs", () => {
  assert.deepEqual(
    resolveTableWidths({ leftWidth: 240, rightWidth: 280 }, { containerWidth: 1440, leftVisible: true, rightVisible: true }),
    { leftWidth: 240, rightWidth: 280 },
  );

  const fitted = resolveTableWidths(
    { leftWidth: 420, rightWidth: 440 },
    { containerWidth: 1120, leftVisible: true, rightVisible: true },
  );

  assert.ok(fitted.leftWidth >= TABLE_WING_LIMITS.left.min);
  assert.ok(fitted.rightWidth >= TABLE_WING_LIMITS.right.min);
  assert.equal(fitted.leftWidth + fitted.rightWidth, 1120 - TABLE_WING_LIMITS.minMain);
  assert.equal(TABLE_BREAKPOINTS.compact, "(max-width: 1100px)");
  assert.equal(TABLE_BREAKPOINTS.narrow, "(max-width: 900px)");
  assert.equal(TABLE_BREAKPOINTS.phone, "(max-width: 719px)");
});
