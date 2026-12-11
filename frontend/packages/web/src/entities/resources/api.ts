import type { FiresideClient, operations } from "@fireside/api-client";
import { responseData } from "../../shared/api/response";

export async function readGameResource(client: FiresideClient, gameId: string, snapshotId: string, documentId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/games/{game_id}/world-documents/{snapshot_id}/{document_id}", {
    params: { path: { game_id: gameId, snapshot_id: snapshotId, document_id: documentId } },
    signal
  }));
}

export async function listGameResources(client: FiresideClient, gameId: string, query: operations["game_search_world"]["parameters"]["query"], signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/games/{game_id}/world-documents", {
    params: { path: { game_id: gameId }, query },
    signal
  }));
}

export async function listModuleResources(client: FiresideClient, moduleId: string, query?: operations["module_world_resources"]["parameters"]["query"], signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/modules/{module_id}/resources", {
    params: { path: { module_id: moduleId }, query },
    signal
  }));
}

export async function readModuleResource(client: FiresideClient, moduleId: string, snapshotId: string, documentId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/modules/{module_id}/resources/{snapshot_id}/{document_id}", {
    params: { path: { module_id: moduleId, snapshot_id: snapshotId, document_id: documentId } },
    signal
  }));
}
