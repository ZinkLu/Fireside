import type { components, FiresideClient } from "@fireside/api-client";
import { responseData } from "../../shared/api/response";

export async function updateWorld(client: FiresideClient, worldId: string, body: components["schemas"]["WorldPatch"]) {
  return await responseData(client.typed.PATCH("/api/v1/worlds/{world_id}", { params: { path: { world_id: worldId } }, body }));
}

export async function deleteWorld(client: FiresideClient, worldId: string) {
  await client.typed.DELETE("/api/v1/worlds/{world_id}", { params: { path: { world_id: worldId } } });
}

export async function forkWorld(client: FiresideClient, worldId: string, body: components["schemas"]["ForkIn"]) {
  return await responseData(client.typed.POST("/api/v1/worlds/{world_id}/fork", { params: { path: { world_id: worldId } }, body }));
}

export async function createWorld(client: FiresideClient, body: components["schemas"]["WorldIn"]) {
  return await responseData(client.typed.POST("/api/v1/worlds", { body }));
}

export async function listWorlds(client: FiresideClient, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/worlds", { signal }));
}

export async function getWorld(client: FiresideClient, worldId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/worlds/{world_id}", { params: { path: { world_id: worldId } }, signal }));
}
