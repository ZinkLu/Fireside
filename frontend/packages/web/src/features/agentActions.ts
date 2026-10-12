// Agent 实例档案的写操作与试调用（作者专用）。保存 / 重置后失效档案键；试调用只写 trace，失效调用记录。
import type { AgentLoopDto, AgentLoopName, AgentProfile, AgentProfileIn, AgentRole, AgentTemplateDto, AgentTemplateIn, InvokeIn, InvokeOut } from "@fireside/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";

export function useAgentMutations(channelId: string) {
  const c = useClient();
  const invalidate = [qk.agents(channelId), ["agentTraces", channelId]];
  return {
    save: useAction((body: AgentProfileIn) => c.PUT<AgentProfile>(`/channels/${channelId}/agents`, { body }), {
      invalidate,
      successText: "档案已保存",
    }),
    reset: useAction((profileId: string) => c.DELETE<AgentProfile>(`/channels/${channelId}/agents/${profileId}`), {
      invalidate,
      successText: "已回到缺省档案",
    }),
  };
}

/** 试调用：在草稿幕（或指定幕）上让该席位的 actor 实例跑一回合；不落事件，只写 trace。 */
export function useInvokeAgent(channelId: string) {
  const c = useClient();
  return useAction((body: InvokeIn) => c.POST<InvokeOut>(`/channels/${channelId}/agents/invoke`, { body }), {
    invalidate: [["agentTraces", channelId]],
  });
}

/** 全局运行引擎（设置页的 Claude / Codex 开关）：返回的是刷新后的引擎列表，直接写回缓存。 */
export function useGlobalAgentLoop() {
  const c = useClient();
  const qc = useQueryClient();
  return useAction((loop: AgentLoopName) => c.PUT<AgentLoopDto[]>("/settings/agent-loop", { body: { loop } }), {
    onSuccess: (loops) => { qc.setQueryData(qk.agentLoops(), loops); },
    invalidate: [["agents"]],
    successText: (loops) => `Agent 改用${loops.find((item) => item.active)?.title ?? "所选引擎"}运行`,
  });
}

/** 全局角色模板的保存 / 重置。模板变了，各剧本档案的有效模型与提示词也跟着变，一并失效。 */
export function useAgentTemplateMutations(role: AgentRole) {
  const c = useClient();
  const invalidate = [qk.agentTemplates(), ["agents"]];
  return {
    save: useAction((body: AgentTemplateIn) => c.PUT<AgentTemplateDto>(`/agent-templates/${role}`, { body }), {
      invalidate,
      successText: "模板已保存",
    }),
    reset: useAction(() => c.DELETE<AgentTemplateDto>(`/agent-templates/${role}`), {
      invalidate,
      successText: "模板已回到缺省",
    }),
  };
}
