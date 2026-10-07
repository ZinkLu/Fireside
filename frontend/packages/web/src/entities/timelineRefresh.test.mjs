import assert from "node:assert/strict";
import { test } from "node:test";
import { QueryClient } from "@tanstack/react-query";
import { refreshTimelineCache } from "./timelineRefresh.ts";

const key = ["timeline", "story"];
const before = { canon_branch_id: "canon", branches: [{ id: "canon" }], acts: [] };
const after = { ...before, branches: [...before.branches, { id: "new-branch" }] };
const client = () => new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } });

test("a new branch navigation waits until its fresh timeline has replaced the cached one", async () => {
  const qc = client(); qc.setQueryData(key, before);
  let release;
  let navigated = false;
  const response = new Promise((resolve) => { release = resolve; });
  const refresh = refreshTimelineCache(qc, key, () => response);
  const navigation = refresh.then(() => {
    assert.ok(qc.getQueryData(key).branches.some((branch) => branch.id === "new-branch"));
    navigated = true;
  });
  await Promise.resolve(); await Promise.resolve();
  assert.equal(navigated, false);
  assert.equal(qc.getQueryData(key).branches.length, 1);
  release(after); await navigation;
  assert.equal(navigated, true); qc.clear();
});

test("a timeline read started before the branch write cannot overwrite the fresh confirmation", async () => {
  const qc = client(); qc.setQueryData(key, before);
  let oldSignal;
  let releaseOld;
  const old = qc.query({ queryKey: key, staleTime: 0, queryFn: ({ signal }) => {
    oldSignal = signal;
    return new Promise((resolve) => { releaseOld = resolve; });
  } }).catch(() => undefined);
  await refreshTimelineCache(qc, key, async () => after);
  assert.equal(oldSignal.aborted, true);
  releaseOld(before); await old;
  await Promise.resolve();
  assert.deepEqual(qc.getQueryData(key), after); qc.clear();
});
