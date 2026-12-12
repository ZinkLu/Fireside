import assert from "node:assert/strict";
import { test } from "node:test";
import {
  clampWingWidth,
  DEFAULT_TABLE_LAYOUT_PREFS,
  parseTableLayoutPrefs,
  resolveTableWidths,
  TABLE_WING_LIMITS,
  tableLayoutStorageKey,
} from "./tableLayoutPrefs.ts";

test("tableLayoutStorageKey scopes layout preferences per game id", () => {
  assert.equal(tableLayoutStorageKey("gam_abc"), "fireside.table-layout:gam_abc");
  assert.notEqual(tableLayoutStorageKey("gam_1"), tableLayoutStorageKey("gam_2"));
});

test("clampWingWidth enforces min, max, and container main-column budget", () => {
  assert.equal(clampWingWidth("left", 100), TABLE_WING_LIMITS.left.min);
  assert.equal(clampWingWidth("left", 999), TABLE_WING_LIMITS.left.max);
  assert.equal(clampWingWidth("right", 100), TABLE_WING_LIMITS.right.min);
  assert.equal(clampWingWidth("right", 999), TABLE_WING_LIMITS.right.max);

  // On a 1120px viewport with a 320px right wing, left can grow to at most 1120 - 320 - 460 = 340px.
  assert.equal(clampWingWidth("left", 420, 1120, 320), 340);
  // Even on a very tight viewport, the wing never drops below its hard min.
  assert.equal(clampWingWidth("left", 300, 800, 320), TABLE_WING_LIMITS.left.min);
});

test("resolveTableWidths preserves compressed preferences and scales oversized pairs to protect center story", () => {
  assert.deepEqual(
    resolveTableWidths({ leftWidth: 240, rightWidth: 280 }, { containerWidth: 1440, leftVisible: true, rightVisible: true }),
    { leftWidth: 240, rightWidth: 280 },
  );

  // 420 + 440 = 860 exceeds 1120 - 460 = 660; both wings scale smoothly so 460px stays free for the story.
  const fitted = resolveTableWidths(
    { leftWidth: 420, rightWidth: 440 },
    { containerWidth: 1120, leftVisible: true, rightVisible: true },
  );

  assert.ok(fitted.leftWidth >= TABLE_WING_LIMITS.left.min);
  assert.ok(fitted.rightWidth >= TABLE_WING_LIMITS.right.min);
  assert.equal(fitted.leftWidth + fitted.rightWidth, 1120 - TABLE_WING_LIMITS.minMain);

  // Single visible wing only checks against its own budget.
  assert.deepEqual(
    resolveTableWidths({ leftWidth: 420, rightWidth: 440 }, { containerWidth: 1000, leftVisible: true, rightVisible: false }),
    { leftWidth: 420, rightWidth: 440 },
  );
});

test("parseTableLayoutPrefs validates JSON payloads and falls back safely on corrupt entries", () => {
  assert.deepEqual(parseTableLayoutPrefs(null), DEFAULT_TABLE_LAYOUT_PREFS);
  assert.deepEqual(parseTableLayoutPrefs("{bad json"), DEFAULT_TABLE_LAYOUT_PREFS);
  assert.deepEqual(parseTableLayoutPrefs("[]"), DEFAULT_TABLE_LAYOUT_PREFS);

  assert.deepEqual(
    parseTableLayoutPrefs(JSON.stringify({ leftWidth: 248, rightWidth: 290, leftCollapsed: false, rightCollapsed: true })),
    { leftWidth: 248, rightWidth: 290, leftCollapsed: false, rightCollapsed: true },
  );

  // Out-of-bounds widths clamp and invalid collapsed types are omitted.
  assert.deepEqual(
    parseTableLayoutPrefs(JSON.stringify({ leftWidth: 90, rightWidth: 900, leftCollapsed: "yes", rightCollapsed: 1 })),
    { leftWidth: TABLE_WING_LIMITS.left.min, rightWidth: TABLE_WING_LIMITS.right.max },
  );
});

test("card mode is scoped to layout and ignores unknown modes", () => {
  for (const cardView of ["native", "module"]) {
    assert.equal(parseTableLayoutPrefs(JSON.stringify({ cardView })).cardView, cardView);
  }

  assert.equal(parseTableLayoutPrefs('{"cardView":"custom"}').cardView, undefined);
});
