// Owner-only engine and template changes.
import type { AgentLoop, AgentLoopName, AgentRole, AgentTemplate, AgentTemplateInput } from "@fireside/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";

/** Update the query cache from the engine list returned by the server. */
export function useGlobalAgentLoop() {
  const c = useClient();
  const qc = useQueryClient();

  return useAction((loop: AgentLoopName) => c.PUT<AgentLoop[]>("/settings/agent-loop", { body: { loop } }), {
    onSuccess: (loops) => { qc.setQueryData(qk.agentLoops(), loops); },
    successText: (loops) => `Agent 改用${loops.find((item) => item.active)?.title ?? "所选引擎"}运行`,
  });
}

/** Save or reset the global role template. */
export function useAgentTemplateMutations(role: AgentRole) {
  const c = useClient();
  const invalidate = [qk.agentTemplates()];

  return {
    save: useAction((body: AgentTemplateInput) => c.PUT<AgentTemplate>(`/agent-templates/${role}`, { body }), {
      invalidate,
      successText: "模板已保存",
    }),
    reset: useAction(() => c.DELETE<AgentTemplate>(`/agent-templates/${role}`), {
      invalidate,
      successText: "模板已恢复默认",
    }),
  };
}
