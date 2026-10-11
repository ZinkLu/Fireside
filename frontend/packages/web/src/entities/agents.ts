// Agent 实例档案与调用记录（作者专用，design/10-backend/20-agents.md §6）。
import type { AgentLoopDto, AgentProfile, AgentTemplateDto, AgentTrace, AgentTraceQuery, AgentTraceSummary } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useChannelScope } from "../shared/view/channelScope";

/** 每个角色 / 席位的有效档案（persisted=false 为缺省档案）。 */
export function useAgentProfiles(channelId: string) {
  const c = useClient();
  const { viewMode } = useChannelScope();
  return useQuery({
    queryKey: qk.agents(channelId),
    queryFn: () => c.GET<AgentProfile[]>(`/channels/${channelId}/agents`),
    enabled: viewMode.kind === "author",
  });
}

/** 已登记的运行引擎及当前安装状态。 */
export function useAgentLoops() {
  const c = useClient();
  return useQuery({ queryKey: qk.agentLoops(), queryFn: () => c.GET<AgentLoopDto[]>("/agent-loops") });
}

/** 全局角色模板：每个角色一份（模型、命门幕模型、系统提示词、缺省工具、运行引擎、harness）。 */
export function useAgentTemplates() {
  const c = useClient();
  return useQuery({ queryKey: qk.agentTemplates(), queryFn: () => c.GET<AgentTemplateDto[]>("/agent-templates") });
}

export function useAgentTraces(channelId: string, params: AgentTraceQuery = {}) {
  const c = useClient();
  const { viewMode } = useChannelScope();
  return useQuery({
    queryKey: qk.agentTraces(channelId, { ...params }),
    queryFn: () => c.GET<AgentTraceSummary[]>(`/channels/${channelId}/agent-traces`, { query: { ...params } }),
    enabled: viewMode.kind === "author",
  });
}

export function useAgentTrace(traceId: string | null | undefined) {
  const c = useClient();
  return useQuery({
    queryKey: qk.agentTrace(traceId ?? ""),
    queryFn: () => c.GET<AgentTrace>(`/agent-traces/${String(traceId)}`),
    enabled: Boolean(traceId),
    staleTime: Infinity,
  });
}
