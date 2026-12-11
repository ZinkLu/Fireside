import type { FiresideClient, operations } from "@fireside/api-client";
import { responseData } from "../../shared/api/response";

export async function listTraces(client: FiresideClient, gameId: string, query?: operations["agents_traces"]["parameters"]["query"], signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/games/{game_id}/agent-traces", { params: { path: { game_id: gameId }, query }, signal }));
}

export async function getTrace(client: FiresideClient, traceId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/agent-traces/{trace_id}", { params: { path: { trace_id: traceId } }, signal }));
}
