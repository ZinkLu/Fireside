// Owner-only engine, template and trace queries.
import type { AgentLoop, AgentTemplate, AgentTrace, AgentTraceSummary } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";

/** Registered engines and their installation status. */
export function useAgentLoops() {
  const c = useClient();

  return useQuery({ queryKey: qk.agentLoops(), queryFn: () => c.GET<AgentLoop[]>("/agent-loops") });
}

/** One global template per seat role. */
export function useAgentTemplates() {
  const c = useClient();

  return useQuery({ queryKey: qk.agentTemplates(), queryFn: () => c.GET<AgentTemplate[]>("/agent-templates") });
}

export function useAgentTraces(gameId: string, seatId?: string, limit = 50) {
  const c = useClient();

  return useQuery({
    queryKey: [...qk.agentTraces(gameId, seatId), limit],
    queryFn: () => c.GET<AgentTraceSummary[]>(`/games/${gameId}/agent-traces`, { query: { seat_id: seatId, limit } }),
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
