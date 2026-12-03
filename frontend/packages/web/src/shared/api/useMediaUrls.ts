import type { Query } from "@fireside/api-client";
import { useEffect, useMemo, useState } from "react";
import { useClient, useGuestSession } from "./client";
import { mediaCache } from "./mediaCache";

const NO_URLS: ReadonlyMap<string, string> = new Map();

/** Resolved media URLs for many asset paths; document pickers list entries that each may carry a portrait. */
export function useMediaUrls(paths: readonly string[], query?: Query): ReadonlyMap<string, string> {
  const client = useClient();
  const session = useGuestSession();
  const token = client.options.token;
  const queryKey = JSON.stringify(query ?? {});

  // A new identity also invalidates revoked URLs when the caller passes another path list.
  const identity = useMemo(
    () => ({ client, session, token, paths: [...paths], queryKey }),
    [client, session, token, paths, queryKey],
  );

  const [resource, setResource] = useState<{ identity: typeof identity; urls: Map<string, string> } | null>(null);

  useEffect(() => {
    const { client, token, paths, queryKey } = identity;

    if (!token || !paths.length) return;
    let active = true;
    // SAFETY: queryKey is JSON.stringify of the caller's Query captured above, so parsing it restores exactly that Query.
    const requestQuery = JSON.parse(queryKey) as Query;

    const leases = paths.map(path => mediaCache.acquire(
      JSON.stringify([client.options.baseUrl, token, path, queryKey]),
      signal => client.blob(path, { signal, query: requestQuery }),
    ));

    void Promise.allSettled(leases.map(lease => lease.promise)).then((results) => {
      if (!active) return;
      const urls = new Map<string, string>();

      paths.forEach((path, index) => {
        const result = results[index];

        if (result.status === "fulfilled") urls.set(path, result.value);
      });
      setResource({ identity, urls });
    });

    return () => { active = false; leases.forEach(lease => { lease.release(); }); };
  }, [identity]);

  return useMemo(() => {
    if (!token) {
      // SAFETY: queryKey is JSON.stringify of the caller's Query captured above, so parsing it restores exactly that Query.
      const requestQuery = JSON.parse(queryKey) as Query;

      return new Map(identity.paths.map(path => [path, client.url(path, requestQuery)]));
    }

    return resource?.identity === identity ? resource.urls : NO_URLS;
  }, [identity, resource, token, client, queryKey]);
}
