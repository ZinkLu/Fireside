import type { ModelSpec } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";

export interface RuntimePolicy {
  test_model: boolean;
  max_upload_mb: number;
}

/** Read-only YAML registry used by runtime model selectors. */
export function useModels() {
  const client = useClient();

  return useQuery({
    queryKey: qk.models(),
    queryFn: async () => {
      const result = await client.GET<ModelSpec[] | { models?: ModelSpec[] }>("/models");

      return Array.isArray(result) ? result : result.models ?? [];
    },
  });
}

/** Runtime behavior needed by the authoring UI; there is no operational settings API. */
export function useRuntimePolicy() {
  const client = useClient();

  return useQuery({
    queryKey: qk.runtime("policy"),
    queryFn: () => client.GET<RuntimePolicy>("/runtime/policy"),
    staleTime: 60_000,
  });
}
