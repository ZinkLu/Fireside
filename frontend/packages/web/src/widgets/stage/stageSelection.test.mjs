import assert from "node:assert/strict";
import { test } from "node:test";
import { selectedStageAct } from "./stageSelection.ts";

const historical = { id: "act-history", branch_id: "branch-canon", status: "committed", depth: 1 };
const draft = { id: "act-draft", branch_id: "branch-canon", status: "draft", depth: 2 };
const screen = { branch_id: "branch-canon", acts: [{ act: historical, events: [] }, { act: draft, events: [] }] };

test("selecting a historical act returns that act even with a live draft", () => {
  assert.equal(selectedStageAct(screen, historical.id), historical);
});
test("an act from a different lineage cannot become the current detail", () => {
  assert.equal(selectedStageAct(screen, "act-other-branch"), draft);
});
test("the default selection follows the latest visible act", () => {
  assert.equal(selectedStageAct(screen, null), draft);
});
test("an empty or not-yet-loaded screen has no selected act", () => {
  assert.equal(selectedStageAct(undefined, historical.id), undefined);
  assert.equal(selectedStageAct({ branch_id: "branch-canon", acts: [] }, historical.id), undefined);
});
