import { getTrace, listTraces } from "./api";
// Owner-only trace queries.
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";

export function useAgentTraces(gameId: string, seatId?: string, limit = 50) {
  const c = useClient();

  return useQuery({
    queryKey: qk.traceList(gameId, seatId, limit),
    queryFn: () => listTraces(c, gameId, { seat_id: seatId, limit }),
  });
}

export function useAgentTrace(traceId: string | null | undefined) {
  const c = useClient();

  return useQuery({
    queryKey: qk.agentTrace(traceId ?? ""),
    queryFn: () => getTrace(c, String(traceId)),
    enabled: Boolean(traceId),
    staleTime: Infinity,
  });
}
