import type { FiresideClient } from "@fireside/api-client";
import { responseData } from "../../shared/api/response";

export async function getRuntimePolicy(client: FiresideClient, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/runtime/policy", { signal }));
}
