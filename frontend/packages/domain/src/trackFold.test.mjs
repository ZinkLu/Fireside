import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";
import { foldTrackNodes, adjacentTrackNode } from "./trackFold.ts";
registerHooks({ resolve(specifier, context, nextResolve) {
  return nextResolve(["./trackFold", "./text", "./terms"].includes(specifier) ? `${specifier}.ts` : specifier, context);
} });
const { layoutTrackGraph } = await import("./track-graph.ts");
const nodes = Array.from({ length: 8 }, (_, i) => ({ id: `a${i}`, row: i + 1, col: 0, isKeyAct: i === 0 || i === 5, isDraft: i === 7, isTip: i === 7 }));
const edges = nodes.slice(1).map((node, i) => ({ from: nodes[i].id, to: node.id, isForkEdge: false }));
test("only non-key passage chains fold and connectivity survives", () => {
  const result = foldTrackNodes(nodes, edges);
  assert.equal(result.nodes.length, 5); assert.deepEqual(result.nodes[1].fold.ids, ["a1", "a2", "a3", "a4"]);
  assert.ok(result.edges.some((edge) => edge.from === "a1" && edge.to === "a5"));
  assert.ok(result.nodes.some((node) => node.isDraft));
});
test("a focused or explicitly expanded passage reveals the original node", () => {
  assert.equal(foldTrackNodes(nodes, edges, new Set(), "a3").nodes.length, 8);
  assert.equal(foldTrackNodes(nodes, edges, new Set(["a1"])).nodes.length, 8);
});
test("arrows navigate tracks spatially and stop at boundaries", () => {
  const parallel = [...nodes, { ...nodes[2], id: "b", col: 1 }];
  assert.equal(adjacentTrackNode(parallel, "a2", "ArrowRight"), "b");
  assert.equal(adjacentTrackNode(parallel, "a2", "ArrowUp"), "a1");
  assert.equal(adjacentTrackNode(parallel, "a0", "ArrowUp"), undefined);
});

function multiBranchTimeline() {
  const acts = Array.from({ length: 100 }, (_, i) => ({ id: `main-${i}`, channel_id: "channel", branch_id: "main", parent_act_id: i ? `main-${i - 1}` : null, depth: i + 1, status: i === 99 ? "draft" : "committed", is_key_act: [0, 30, 70].includes(i) }));
  const branches = [{ id: "main", channel_id: "channel", name: "正传", line_kind: "canon", status: "active", tip_act_id: "main-98", draft_act_id: "main-99" }];
  for (let branch = 0; branch < 4; branch++) {
    const fork = 10 + branch * 20;
    const id = `parallel-${branch}`;
    branches.push({ id, channel_id: "channel", name: id, line_kind: "parallel", status: branch === 3 ? "abandoned" : "active", tip_act_id: `${id}-24`, forked_from_act_id: `main-${fork}` });
    for (let index = 0; index < 25; index++) {
      acts.push({ id: `${id}-${index}`, channel_id: "channel", branch_id: id, parent_act_id: index ? `${id}-${index - 1}` : `main-${fork}`, depth: fork + index + 2, status: "committed", is_key_act: index === 12 });
    }
  }
  return { channel_id: "channel", canon_branch_id: "main", root_act_id: "main-0", roots: ["main-0"], branches, acts };
}

test("200 acts across five branches fold without losing forks, key acts, tips or connectivity", () => {
  const timeline = multiBranchTimeline();
  assert.equal(timeline.acts.length, 200);
  const layout = layoutTrackGraph(timeline);
  const byId = new Map(layout.nodes.map((node) => [node.id, node]));
  const represented = layout.nodes.flatMap((node) => node.fold?.ids ?? [node.id]);
  assert.equal(represented.length, 200);
  assert.equal(new Set(represented).size, 200);
  assert.ok(layout.nodes.length < 80);
  for (const act of timeline.acts.filter((act) => act.is_key_act || act.status === "draft")) assert.ok(byId.has(act.id), act.id);
  for (const branch of timeline.branches) {
    assert.ok(byId.has(branch.tip_act_id));
    if (branch.forked_from_act_id) {
      assert.ok(byId.get(branch.forked_from_act_id).isFork);
      assert.ok(byId.has(`${branch.id}-0`));
    }
  }
  assert.ok(layout.nodes.filter((node) => node.isCanon).every((node) => node.col === 0 && node.lineStyle === "ink"));
  assert.ok(layout.nodes.filter((node) => node.act.branch_id === "parallel-3").every((node) => node.lineStyle === "dashed"));
  for (const edge of layout.edges) {
    assert.ok(byId.has(edge.from) && byId.has(edge.to));
    assert.ok(byId.get(edge.from).row < byId.get(edge.to).row);
  }
  assert.deepEqual(layout, layoutTrackGraph(timeline));
  assert.deepEqual(layout.warnings, []);
});

test("a focused hidden act expands only its passage and arrows map the 200-act layout", () => {
  const timeline = multiBranchTimeline();
  const layout = layoutTrackGraph(timeline);
  const focused = layoutTrackGraph(timeline, new Set(), "parallel-0-7");
  assert.ok(focused.nodes.some((node) => node.id === "parallel-0-7"));
  assert.deepEqual(focused.nodes, layoutTrackGraph(timeline, new Set(["parallel-0-0"])).nodes);
  assert.ok(focused.nodes.length > layout.nodes.length && focused.nodes.length < 200);
  assert.equal(adjacentTrackNode(layout.nodes, "main-10", "ArrowRight"), "parallel-0-0");
  assert.equal(adjacentTrackNode(layout.nodes, "parallel-0-12", "ArrowUp"), "parallel-0-0");
  assert.equal(adjacentTrackNode(layout.nodes, "parallel-0-12", "ArrowDown"), "parallel-0-13");
  assert.equal(adjacentTrackNode(layout.nodes, "main-0", "ArrowUp"), undefined);
  assert.equal(adjacentTrackNode(layout.nodes, "main-0", "ArrowLeft"), undefined);
});

test("200-act multi-branch layout stays within the 50ms budget", (t) => {
  const timeline = multiBranchTimeline();
  const durations = Array.from({ length: 25 }, () => {
    const start = performance.now();
    layoutTrackGraph(timeline);
    return performance.now() - start;
  }).sort((a, b) => a - b);
  const p95 = durations[Math.ceil(durations.length * .95) - 1];
  t.diagnostic(JSON.stringify({ acts: 200, branches: 5, samples: durations.length, medianMs: durations[12], p95Ms: p95, maxMs: durations.at(-1) }));
  assert.ok(p95 < 50, `layout p95 ${p95.toFixed(2)}ms exceeds 50ms`);
});
