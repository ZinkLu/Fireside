import type { TimelineView } from "@fireside/api-client";
import type { QueryClient, QueryKey } from "@tanstack/react-query";

/** A branch write or an unknown deep link needs a new response, not an older in-flight read. */
export async function refreshTimelineCache(client: QueryClient, key: QueryKey, read: (signal: AbortSignal) => Promise<TimelineView>) {
  await client.cancelQueries({ queryKey: key, exact: true });
  return client.query({ queryKey: key, queryFn: ({ signal }) => read(signal), staleTime: 0 });
}
