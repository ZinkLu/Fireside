import assert from "node:assert/strict";
import { test } from "node:test";
import { exploreGraph, filterEventGraph, graphFocusId, layoutEventGraph } from "./eventGraphModel.ts";

const nodes = ["a", "b", "c", "d", "island"].map((id) => ({ id }));
const edges = [{ source: "a", target: "b" }, { source: "b", target: "c" }, { source: "c", target: "a" }, { source: "c", target: "d" }, { source: "d", target: "missing" }];
test("BFS respects hops, cycles, disconnected nodes and missing endpoints", () => {
  assert.deepEqual(exploreGraph(nodes, edges, "b", 1).nodes.map((node) => node.id), ["a", "b", "c"]);
  assert.deepEqual(exploreGraph(nodes, edges, "b", 2).nodes.map((node) => node.id), ["a", "b", "c", "d"]);
  assert.deepEqual(exploreGraph(nodes, edges, "unknown", 2).nodes, []);
  assert.equal(exploreGraph(nodes, edges, "island", 2).edges.length, 0);
});
test("bounded traversal retains the focus and never produces dangling edges", () => {
  const result = exploreGraph(nodes, edges, "d", 3, 2);
  assert.deepEqual(result.nodes.map((node) => node.id), ["c", "d"]);
  assert.equal(result.truncated, true);
  assert.deepEqual(result.edges, [{ source: "c", target: "d" }]);
});
test("search filtering removes excluded events and their derived relation edges", () => {
  const graphNodes = [{ id: "a", event_id: "a", kind: "event" }, { id: "b", event_id: "b", kind: "event" }, { id: "p", kind: "entity" }, { id: "q", kind: "entity" }];
  const graphEdges = [{ id: "1", source: "a", target: "p", event_id: "a", kind: "participation" }, { id: "2", source: "b", target: "q", event_id: "b", kind: "participation" }, { id: "3", source: "p", target: "q", event_id: "b", kind: "relation" }];
  const result = filterEventGraph(graphNodes, graphEdges, new Set(["a"]));
  assert.deepEqual(result.nodes.map((node) => node.id), ["a", "p"]);
  assert.deepEqual(result.edges.map((edge) => edge.id), ["1"]);
});
test("layout is stable across network order, includes prose events and keeps cards apart", () => {
  const graphNodes = Array.from({ length: 12 }, (_, index) => ({ id: `e${index}`, kind: "event", seq: index, depth: 1 }));
  graphNodes.push(...Array.from({ length: 8 }, (_, index) => ({ id: `p${index}`, kind: "entity" })));
  const a = layoutEventGraph(graphNodes, []);
  const b = layoutEventGraph([...graphNodes].reverse(), []);
  assert.deepEqual(a, b);
  const positions = [...a.positions.values()];
  assert.equal(new Set(positions.map(({ x, y }) => `${x}:${y}`)).size, graphNodes.length);
  assert.ok(positions.every(({ x, y }) => x > 0 && x < a.width && y > 0 && y < a.height));
});

test("overview retains all visible nodes instead of treating a null entity event_id as focus", () => {
  const graphNodes = [{ id: "event", event_id: "event", kind: "event" }, { id: "entity", event_id: null, kind: "entity" }, { id: "isolated", event_id: "isolated", kind: "event" }];
  assert.equal(graphFocusId(graphNodes, null), null);
  assert.equal(graphFocusId(graphNodes, "entity"), "entity");
  assert.equal(exploreGraph(graphNodes, [], graphFocusId(graphNodes, null), 1).nodes.length, 3);
});

test("relation-only projections retain explicit endpoints for matching evidence events", () => {
  const nodes = [{ id: "event", event_id: "event", kind: "event" }, { id: "person", kind: "entity" }, { id: "place", kind: "entity" }];
  const edges = [{ id: "relation", source: "person", target: "place", event_id: "event", kind: "relation" }];
  const result = filterEventGraph(nodes, edges, new Set(["event"]));
  assert.equal(result.nodes.length, 3);
  assert.deepEqual(result.edges, edges);
});
