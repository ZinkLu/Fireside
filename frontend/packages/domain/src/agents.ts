import type { AgentRole } from "@fireside/api-client";

// 工具名是封闭集合（design/10-backend/20-agents.md §3.1 / §4.3）。
// 角色视角与作者视角的工具不相交：actor 只能开角色工具，其余实例只能开作者工具。
export const SEAT_TOOLS = ["inner_monologue", "recall", "what_i_know_about", "look_around"] as const;
export const AUTHOR_TOOLS = ["seat_profile", "search_facts"] as const;

export const AGENT_TOOLS_BY_ROLE: Record<AgentRole, readonly string[]> = {
  actor: SEAT_TOOLS,
  director: AUTHOR_TOOLS,
  narrator: AUTHOR_TOOLS,
  summarizer: AUTHOR_TOOLS,
  direction_assistant: AUTHOR_TOOLS,
  authoring_assistant: [],
  driver: AUTHOR_TOOLS,
};
