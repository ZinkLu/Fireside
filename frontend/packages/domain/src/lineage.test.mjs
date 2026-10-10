import assert from "node:assert/strict";
import { test } from "node:test";
import { lineageIndex, lineagePath } from "./lineage.ts";

// 守护的不变式（血统推导：parent_act_id 是唯一事实，branch_id 不参与推导）：
// 1. lineagePath 返回根 → 指定幕的祖先链；根幕的路径是自身。
// 2. 分岔共享分岔点之前的祖先：LCA 是两条血统的最后一个公共元素，且它在两边下标一致。
// 3. 平行线的血统跨支回溯到主线（父指针可以指向另一条 branch 的幕）。
// 4. lineageIndex 给血统上每幕一个从 0 开始的连续下标；血统之外的幕不在表里。
// 5. 边界：不在 acts 里的幕自成一条血统；悬空父指针照样进链成为根；父指针成环时截断而不死循环。

const act = (id, parent) => ({ id, parent_act_id: parent });

test("a linear chain walks root to tip, and the root is its own path", () => {
  const acts = [act("a", null), act("b", "a"), act("c", "b")];
  assert.deepEqual(lineagePath(acts, "c"), ["a", "b", "c"]);
  assert.deepEqual(lineagePath(acts, "b"), ["a", "b"]);
  assert.deepEqual(lineagePath(acts, "a"), ["a"]);
  assert.deepEqual(lineagePath([{ id: "root" }], "root"), ["root"]); // 父指针缺省视为根
});

test("forked branches share exactly their common ancestor prefix", () => {
  const acts = [act("a", null), act("b", "a"), act("c", "b"), act("d", "b"), act("e", "d")];
  const main = lineagePath(acts, "c");
  const fork = lineagePath(acts, "e");
  assert.deepEqual(main, ["a", "b", "c"]);
  assert.deepEqual(fork, ["a", "b", "d", "e"]);
  let lca = null;
  for (let i = 0; i < Math.min(main.length, fork.length) && main[i] === fork[i]; i++) lca = main[i];
  assert.equal(lca, "b"); // 分岔点即 LCA
  assert.equal(lineageIndex(acts, "c").get("b"), lineageIndex(acts, "e").get("b"));
});

test("a parallel branch's lineage crosses branch boundaries via parent pointers", () => {
  const acts = [
    act("main-0", null), act("main-1", "main-0"), act("main-2", "main-1"),
    act("para-0", "main-2"), act("para-1", "para-0"),
  ].map((a) => ({ ...a, branch_id: a.id.startsWith("para") ? "parallel" : "main" }));
  assert.deepEqual(lineagePath(acts, "para-1"), ["main-0", "main-1", "main-2", "para-0", "para-1"]);
});

test("lineageIndex numbers the lineage contiguously from the root and excludes other branches", () => {
  const acts = [act("a", null), act("b", "a"), act("c", "b"), act("x", "a")];
  const index = lineageIndex(acts, "c");
  assert.deepEqual([...index.entries()], [["a", 0], ["b", 1], ["c", 2]]);
  assert.equal(index.has("x"), false); // 同代岔支不在血统里
  assert.equal(index.get("a"), 0);
  assert.equal(index.get("c"), 2);
});

test("an unknown tip is its own lineage, and a dangling parent still heads the chain", () => {
  assert.deepEqual(lineagePath([], "ghost"), ["ghost"]);
  assert.deepEqual([...lineageIndex([], "ghost").entries()], [["ghost", 0]]);
  // 悬空父指针：acts 里没有父幕时，路径信任指针，把缺失的父 id 当作根
  assert.deepEqual(lineagePath([act("tip", "missing-parent")], "tip"), ["missing-parent", "tip"]);
});

test("cycles truncate instead of looping forever", () => {
  assert.deepEqual(lineagePath([act("a", "b"), act("b", "a")], "a"), ["b", "a"]);
  assert.deepEqual(lineagePath([act("self", "self")], "self"), ["self"]);
  const path = lineagePath([act("a", "c"), act("b", "a"), act("c", "b")], "a");
  assert.equal(new Set(path).size, path.length); // 截断后无重复
  assert.equal(path.at(-1), "a"); // 终点始终是被查询的幕
});
