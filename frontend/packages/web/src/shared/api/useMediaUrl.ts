import type { Query } from "@fireside/api-client";
import { useEffect, useMemo, useState } from "react";
import { mediaCache } from "./mediaCache";
import { errorText } from "../i18n/errors";
import { useClient, useGuestSession } from "./client";

/** Media elements cannot attach Bearer headers. Keep authenticated bytes in a short-lived blob URL. */
export function useMediaUrl(path: string | null, enabled = true, query?: Query): { url: string | undefined; isLoading: boolean; error: string | undefined } {
  const client = useClient();
  const session = useGuestSession();
  const token = client.options.token;
  const asSeat = client.options.asSeat;
  const queryKey = JSON.stringify(query ?? {});
  // A new identity also invalidates a revoked URL when a disabled request is enabled again.
  const identity = useMemo(() => ({ client, session, token, asSeat, path, queryKey, enabled }), [client, session, token, asSeat, path, queryKey, enabled]);
  const [resource, setResource] = useState<{ identity: typeof identity; url?: string; error?: string } | null>(null);

  useEffect(() => {
    const { client, token, asSeat, path, queryKey, enabled } = identity;
    if (!path || !enabled || !token) return;
    let active = true;
    // Serialize the caller-owned query to avoid restarting for a new inline object each render.
    const requestQuery = JSON.parse(queryKey) as Query;
    const lease = mediaCache.acquire(JSON.stringify([client.options.baseUrl, token, asSeat, path, queryKey]), (signal) => client.blob(path, { signal, query: requestQuery }));
    void lease.promise.then((url) => { if (active) setResource({ identity, url }); }).catch((error: unknown) => { if (active) setResource({ identity, error: errorText(error) }); });
    return () => { active = false; lease.release(); };
  }, [identity]);

  if (!path || !enabled) return { url: undefined, isLoading: false, error: undefined };
  if (!token) return { url: client.url(path, query), isLoading: false, error: undefined };
  const current = resource?.identity === identity ? resource : null;
  return { url: current?.url, isLoading: current === null, error: current?.error };
}
