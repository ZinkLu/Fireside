import { getRuntimePolicy } from "./api";
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";

export interface RuntimePolicy {
  test_model: boolean;
  max_upload_mb: number;
}

/** Runtime behavior needed by the authoring UI; there is no operational settings API. */
export function useRuntimePolicy() {
  const client = useClient();

  return useQuery({
    queryKey: qk.runtime("policy"),
    queryFn: () => getRuntimePolicy(client),
    staleTime: 60_000,
  });
}
