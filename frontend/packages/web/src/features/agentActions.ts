// Agent 实例档案的写操作与试调用（作者专用）。保存 / 重置后失效档案键；试调用只写 trace，失效调用记录。
import type { AgentProfile, AgentProfileIn, InvokeIn, InvokeOut } from "@fireside/api-client";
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
