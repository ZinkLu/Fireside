import test from "node:test";
import assert from "node:assert/strict";
import { committedPublicationActs } from "./publicationSource.ts";

test("publishing a parallel line includes inherited history and excludes siblings and draft", () => {
  const acts = [
    { id: "root", status: "committed" },
    { id: "canon", status: "committed", parent_act_id: "root" },
    { id: "parallel", status: "committed", parent_act_id: "root" },
    { id: "draft", status: "draft", parent_act_id: "parallel" },
  ];
  assert.deepEqual(committedPublicationActs(acts, { draft_act_id: "draft", tip_act_id: "parallel" }).map((a) => a.id), ["root", "parallel"]);
  assert.deepEqual(committedPublicationActs(acts, undefined), []);
  assert.deepEqual(committedPublicationActs([{ id: "draft", status: "draft" }], { draft_act_id: "draft" }), []);
});
