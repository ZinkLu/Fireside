import assert from "node:assert/strict";
import test from "node:test";
import {
  cancelManualRollGrab,
  commitManualRollGrab,
  completeActiveRollStage,
  createInitialRollStageState,
  reconcileRollStage,
  startManualRollGrab,
} from "./rollStageState.ts";

const makeEntry = (id) => ({
  id,
  actor: "白小楼",
  roll: {
    actor: "白小楼",
    reason: "察看门闩",
    formula: "1d20+4",
    dice: [14],
    value: 18,
    target: 13,
    comparator: ">=",
    success: true,
  },
});

test("reconcileRollStage enqueues unseen live rolls once and completes them in FIFO order", () => {
  let state = createInitialRollStageState("game-1:player");
  state = reconcileRollStage(state, "game-1:player", [makeEntry("r1")], false);
  assert.deepEqual(state.queue.map((item) => item.id), ["r1"]);

  // Re-reconciling the same roll does not duplicate it.
  const same = reconcileRollStage(state, "game-1:player", [makeEntry("r1")], false);
  assert.equal(same, state);

  state = reconcileRollStage(state, "game-1:player", [makeEntry("r1"), makeEntry("r2")], false);
  assert.deepEqual(state.queue.map((item) => item.id), ["r1", "r2"]);

  state = completeActiveRollStage(state);
  assert.deepEqual(state.queue.map((item) => item.id), ["r2"]);

  // Completed roll stays marked seen and never re-triggers.
  const afterComplete = reconcileRollStage(state, "game-1:player", [makeEntry("r1"), makeEntry("r2")], false);
  assert.equal(afterComplete, state);
});

test("reconcileRollStage skips queueing under reduced motion while still recording seen IDs", () => {
  let state = createInitialRollStageState("game-1:player");
  state = reconcileRollStage(state, "game-1:player", [makeEntry("r1")], true);
  assert.equal(state.queue.length, 0);
  assert.deepEqual(state.seenIds, ["r1"]);
});

test("reconcileRollStage resets queue cleanly when viewKey changes", () => {
  let state = createInitialRollStageState("game-1:player");
  state = reconcileRollStage(state, "game-1:player", [makeEntry("r1")], false);
  assert.equal(state.queue.length, 1);

  state = reconcileRollStage(state, "game-2:gm", [], false);
  assert.equal(state.viewKey, "game-2:gm");
  assert.equal(state.queue.length, 0);
  assert.equal(state.seenIds.length, 0);
});

test("committed manual grab binds the incoming live roll without double-queueing", () => {
  let state = createInitialRollStageState("game-1:player");
  state = startManualRollGrab(state, {
    id: "grab-1",
    formula: "1d20+4",
    startX: 500,
    startY: 700,
    onCommit: () => {},
  });
  assert.ok(state.manual);
  assert.equal(state.manual.committed, false);

  state = commitManualRollGrab(state);
  assert.equal(state.manual.committed, true);

  state = reconcileRollStage(state, "game-1:player", [makeEntry("r-server-1")], false);
  assert.equal(state.manual.boundEntry?.id, "r-server-1");
  assert.equal(state.queue.length, 0, "bound manual roll must not also enqueue a duplicate auto-roll");

  state = completeActiveRollStage(state);
  assert.equal(state.manual, null);

  // Cancelling an uncommitted grab leaves queue clean.
  state = startManualRollGrab(state, {
    id: "grab-2",
    formula: "1d8",
    startX: 400,
    startY: 600,
    onCommit: () => {},
  });
  state = cancelManualRollGrab(state);
  assert.equal(state.manual, null);
});
