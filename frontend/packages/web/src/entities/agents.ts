// Owner-only trace queries.
import type { AgentTrace, AgentTraceSummary } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";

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
