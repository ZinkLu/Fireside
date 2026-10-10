import assert from "node:assert/strict";
import { test } from "node:test";
import { AGENT_TOOLS_BY_ROLE, AUTHOR_TOOLS, SEAT_TOOLS } from "./agents.ts";

// 守护的不变式（agent 工具权限表，design/10-backend/20-agents.md §3.1/§4.3 与后端 TOOL_PERSPECTIVE 的前端镜像）：
// 1. 工具名是封闭集合：席位视角 4 个 + 作者视角 2 个，不增不减（新增工具须同步后端与术语表）。
// 2. 角色视角与作者视角的工具不相交（INV-1 在工具层的构造保证：给 actor 开 search_facts 就是全知泄漏）。
// 3. AGENT_TOOLS_BY_ROLE 覆盖且仅覆盖全部 AgentRole：actor 只开席位工具且必含内心独白
//    （独白是角色工具而非模型 thinking）；其余实例只开作者工具；创作助手不开任何工具（不走回合循环）。
// 4. 表间一致：角色表里出现的每个工具都来自封闭集合，不自带旁路列表。

const ROLES = ["actor", "director", "narrator", "summarizer", "direction_assistant", "driver", "authoring_assistant"];
const INSTANCES = ["director", "narrator", "summarizer", "direction_assistant", "driver"];

test("the tool universe is the closed set from the design doc, split by perspective", () => {
  assert.deepEqual([...SEAT_TOOLS].sort(), ["inner_monologue", "look_around", "recall", "what_i_know_about"]);
  assert.deepEqual([...AUTHOR_TOOLS].sort(), ["search_facts", "seat_profile"]);
  assert.equal(new Set([...SEAT_TOOLS, ...AUTHOR_TOOLS]).size, 6); // 桶内无重复，全集恰好 6 个
});

test("seat-view tools and author-view tools are disjoint", () => {
  for (const t of SEAT_TOOLS) assert.equal(AUTHOR_TOOLS.includes(t), false, t);
});

test("the role table covers every AgentRole and no unknown role leaks in", () => {
  assert.deepEqual(Object.keys(AGENT_TOOLS_BY_ROLE).sort(), [...ROLES].sort());
});

test("the actor opens only seat tools, and inner monologue is a tool, not thinking", () => {
  assert.deepEqual(AGENT_TOOLS_BY_ROLE.actor, SEAT_TOOLS);
  assert.equal(SEAT_TOOLS.includes("inner_monologue"), true);
});

test("every non-actor instance opens exactly the author bucket; the authoring assistant opens none", () => {
  for (const role of INSTANCES) assert.deepEqual(AGENT_TOOLS_BY_ROLE[role], AUTHOR_TOOLS, role);
  assert.deepEqual(AGENT_TOOLS_BY_ROLE.authoring_assistant, []);
});

test("every role that runs turns has at least one tool", () => {
  for (const role of ROLES) {
    if (role !== "authoring_assistant") assert.ok(AGENT_TOOLS_BY_ROLE[role].length > 0, role);
  }
});

test("the role table never offers a tool outside the closed universe", () => {
  const universe = new Set([...SEAT_TOOLS, ...AUTHOR_TOOLS]);
  for (const role of ROLES) for (const t of AGENT_TOOLS_BY_ROLE[role]) assert.ok(universe.has(t), `${role}:${t}`);
});
